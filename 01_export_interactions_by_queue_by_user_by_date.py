import json
import os
import time
import csv
from datetime import datetime, date
import logging
import PureCloudPlatformClientV2
from PureCloudPlatformClientV2.rest import ApiException

def json_datetime_serializer(obj):
    """JSON serializer for objects not serializable by default json code"""
    if isinstance(obj, (datetime, date)):
        return obj.isoformat()
    raise TypeError ("Type %s not serializable" % type(obj))

def flatten_conversation(conversation):
    """
    Parses a single complex conversation object and flattens it
    into a simple dictionary with only the required fields.
    """
    row = {
        'Conversation ID': conversation.get('conversation_id'),
        'Start Time': conversation.get('conversation_start'),
        'End Time': conversation.get('conversation_end'),
        'Direction': conversation.get('originating_direction'),
        'ANI (Caller ID)': 'N/A',
        'DNIS (Dialed Number)': 'N/A',
        'Queue Name': 'N/A',
        'Agent Name': 'N/A',
        'Agent ID': 'N/A'
    }
    for participant in conversation.get('participants', []):
        purpose = participant.get('purpose')
        if purpose == 'acd' and row['Queue Name'] == 'N/A':
            row['Queue Name'] = participant.get('participant_name')
        elif purpose == 'agent' and row['Agent Name'] == 'N/A':
            row['Agent Name'] = participant.get('participant_name')
            row['Agent ID'] = participant.get('user_id')
        elif purpose == 'customer' or purpose == 'external':
            if row['ANI (Caller ID)'] == 'N/A':
                for session in participant.get('sessions', []):
                    if session.get('ani'): row['ANI (Caller ID)'] = session.get('ani')
                    if session.get('dnis'): row['DNIS (Dialed Number)'] = session.get('dnis')
                    if row['ANI (Caller ID)'] != 'N/A' and row['DNIS (Dialed Number)'] != 'N/A': break
    return row


class GenesysExporter:
    """
    A class to handle exporting and processing data (Users, Queues, Interactions)
    from a Genesys Cloud organization.
    """

    def __init__(self, config_path='config.json'):
        self.logger = self._setup_logging()
        self.logger.info("GenesysExporter instance created.")
        self.config = self._load_config(config_path)
        self.api_client = self._authenticate_and_get_client()
        self.users_api = PureCloudPlatformClientV2.UsersApi(self.api_client)
        self.routing_api = PureCloudPlatformClientV2.RoutingApi(self.api_client)
        self.conversations_api = PureCloudPlatformClientV2.ConversationsApi(self.api_client)
        if not os.path.exists("export"):
            try:
                os.makedirs("export")
                self.logger.info("Created 'export' directory.")
            except OSError as e:
                self.logger.error(f"Failed to create 'export' directory: {e}")
                raise

    def _setup_logging(self):
        log_filename = "process.log"
        logger = logging.getLogger("GenesysExporter")
        logger.setLevel(logging.INFO)
        if logger.hasHandlers(): logger.handlers.clear()
        file_handler = logging.FileHandler(log_filename, mode='a')
        file_formatter = logging.Formatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s')
        file_handler.setFormatter(file_formatter)
        logger.addHandler(file_handler)
        console_handler = logging.StreamHandler()
        console_formatter = logging.Formatter('%(message)s')
        console_handler.setFormatter(console_formatter)
        logger.addHandler(console_handler)
        return logger

    def _load_config(self, config_path):
        self.logger.info(f"Attempting to load configuration from {config_path}...")
        with open(config_path) as f:
            return json.load(f)

    def _authenticate_and_get_client(self):
        self.logger.info("Reading credentials and region from config...")
        client_id = self.config.get('GENESYS_CLOUD_CLIENT_ID')
        client_secret = self.config.get('GENESYS_CLOUD_CLIENT_SECRET')
        region = self.config.get('GENESYS_CLOUD_REGION', '').lower()
        if not all([client_id, client_secret, region]):
            raise ValueError("Missing required config values in config.json")
        try:
            api_region = PureCloudPlatformClientV2.PureCloudRegionHosts[region]
            PureCloudPlatformClientV2.configuration.host = api_region.get_api_host()
            self.logger.info(f"Genesys Cloud API host set to: {PureCloudPlatformClientV2.configuration.host}")
        except KeyError:
            raise ValueError(f"Invalid region specified: '{region}'. Check config.json.")
        api_client = PureCloudPlatformClientV2.ApiClient()
        try:
            self.logger.info("Attempting to authenticate the ApiClient instance...")
            api_client.get_client_credentials_token(client_id, client_secret)
            self.logger.info("ApiClient instance successfully authenticated.")
            return api_client
        except ApiException as e:
            self.logger.error(f"ApiException during authentication: {e.body}")
            raise

    def _save_data_to_json(self, data, filename_base):
        filepath = f"export/{filename_base}.json"
        if os.path.exists(filepath):
            timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
            os.rename(filepath, f"export/{filename_base}_{timestamp}.json")
        self.logger.info(f"Saving {len(data)} records to: {filepath}")
        with open(filepath, 'w') as f:
            json.dump(data, f, indent=4, default=json_datetime_serializer)

    def export_users(self):
        self.logger.info("--- Starting User Export ---")
        all_users = []
        page_num = 1
        while True:
            try:
                response = self.users_api.get_users(page_size=100, page_number=page_num, state='active', sort_order='ASC')
                if not response.entities: break
                all_users.extend(response.entities)
                self.logger.info(f"Fetched page {page_num} with {len(response.entities)} users.")
                page_num += 1
            except ApiException as e:
                self.logger.error(f"Exception calling UsersApi->get_users: {e.body}"); return
        self.logger.info(f"Total active users fetched: {len(all_users)}")
        raw_users_data = [{"id": u.id, "name": u.name, "email": u.email} for u in all_users]
        self._save_data_to_json(raw_users_data, "export_raw_all_users")
        emails_to_filter = self.config.get("EMAIL_ADDRESSES", [])
        if emails_to_filter:
            washed_users_data = [u for u in raw_users_data if u["email"] in emails_to_filter]
        else:
            washed_users_data = raw_users_data  

        self._save_data_to_json(washed_users_data, "export_washed_all_users")

        self.logger.info("--- User Export Complete ---")

    def export_queues(self):
        self.logger.info("--- Starting Queue Export ---")
        all_queues = []
        page_num = 1
        while True:
            try:
                response = self.routing_api.get_routing_queues(page_number=page_num, page_size=100, sort_order='asc')
                if not response.entities: break
                all_queues.extend(response.entities)
                self.logger.info(f"Fetched page {page_num} with {len(response.entities)} queues.")
                page_num += 1
            except ApiException as e:
                self.logger.error(f"Exception calling RoutingApi->get_routing_queues: {e.body}"); return
        self.logger.info(f"Total queues fetched: {len(all_queues)}")
        raw_queues_data = [{"id": q.id, "name": q.name} for q in all_queues]
        self._save_data_to_json(raw_queues_data, "export_raw_all_queues")

        queues_to_filter = self.config.get("QUEUE_NAMES", [])
        if queues_to_filter:
            washed_queues_data = [q for q in raw_queues_data if q["name"] in queues_to_filter]
        else:
            washed_queues_data = raw_queues_data 

        self._save_data_to_json(washed_queues_data, "export_washed_all_queues")

        self.logger.info("--- Queue Export Complete ---")

    def export_interactions(self):
        self.logger.info("--- Starting Interaction Export ---")
        interval = self.config.get("INTERVAL")
        if not interval:
            self.logger.error("INTERVAL not specified in config.json."); return
        try:
            self.logger.info(f"Submitting analytics job for interval: {interval}...")
            job_body = {"interval": interval}
            job = self.conversations_api.post_analytics_conversations_details_jobs(job_body)
            job_id = job.job_id
            self.logger.info(f"Job submitted successfully. Job ID: {job_id}")
            self.logger.info(f"Polling job status for Job ID: {job_id}...")
            while True:
                job_status = self.conversations_api.get_analytics_conversations_details_job(job_id)
                self.logger.info(f"Job {job_id} status: {job_status.state}")
                if job_status.state == 'FULFILLED': break
                if job_status.state in ['FAILED', 'CANCELLED']:
                    self.logger.error(f"Job {job_id} ended with status: {job_status.state}."); return
                time.sleep(10)
            self.logger.info(f"Job {job_id} fulfilled. Fetching all results...")
            all_conversations = []
            self.logger.info("Fetching the FIRST page of results...")
            page_response = self.conversations_api.get_analytics_conversations_details_job_results(job_id, page_size=100)
            if page_response.conversations:
                all_conversations.extend(page_response.conversations)
                self.logger.info(f"Fetched {len(page_response.conversations)} conversations. Total so far: {len(all_conversations)}")
            cursor = page_response.cursor
            while cursor:
                self.logger.info("Fetching a SUBSEQUENT page of results...")
                page_response = self.conversations_api.get_analytics_conversations_details_job_results(job_id, cursor=cursor, page_size=100)
                if page_response.conversations:
                    all_conversations.extend(page_response.conversations)
                    self.logger.info(f"Fetched {len(page_response.conversations)} conversations. Total so far: {len(all_conversations)}")
                cursor = page_response.cursor
                time.sleep(1)
            self.logger.info(f"All pages fetched. Total interactions found: {len(all_conversations)}")
            results_as_dict = [conv.to_dict() for conv in all_conversations]
            self._save_data_to_json(results_as_dict, "export_raw_interactions")
        except ApiException as e:
            self.logger.error(f"API Error during interaction export: {e.body}")
            return
        self.logger.info("--- Interaction Export Complete ---")

    def wash_and_process_interactions(self):
        """
        NEW METHOD: Reads the raw interaction file and filters it based on the
        washed user and queue files, producing a final CSV and JSON.
        """
        self.logger.info("--- Starting Interaction Washing and Processing ---")
        
        raw_interactions_file = 'export/export_raw_interactions.json'
        washed_queues_file = 'export/export_washed_all_queues.json'
        washed_users_file = 'export/export_washed_all_users.json'
        
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        output_csv_file = f'export/washed_interactions_{timestamp}.csv'
        output_json_file = f'export/washed_interactions.json' 

        try:
            self.logger.info(f"Loading washed queues from {washed_queues_file}...")
            with open(washed_queues_file, 'r') as f:
                washed_queues = {q['name'] for q in json.load(f)}
            self.logger.info(f"Loaded {len(washed_queues)} queues to filter by.")

            self.logger.info(f"Loading washed users from {washed_users_file} to create an email lookup map...")
            with open(washed_users_file, 'r') as f:
                user_id_to_email_map = {user['id']: user['email'] for user in json.load(f)}
            self.logger.info(f"Loaded {len(user_id_to_email_map)} users to filter by.")

            self.logger.info(f"Reading raw interaction data from {raw_interactions_file}...")
            with open(raw_interactions_file, 'r') as f:
                raw_data = json.load(f)
            self.logger.info(f"Found {len(raw_data)} total conversations to process.")

            filtered_rows = []
            for conversation in raw_data:
                flattened_row = flatten_conversation(conversation)
                agent_id = flattened_row['Agent ID']
                queue_name = flattened_row['Queue Name']
                
                if (queue_name in washed_queues and agent_id in user_id_to_email_map):
                    flattened_row['Agent Name'] = user_id_to_email_map[agent_id]
                    filtered_rows.append(flattened_row)
            
            self.logger.info(f"Found {len(filtered_rows)} conversations matching the washed lists.")

            if not filtered_rows:
                self.logger.warning("No matching interactions found to write to CSV or JSON.")
            else:
                # Write to CSV
                self.logger.info(f"Writing {len(filtered_rows)} matching rows to {output_csv_file}...")
                headers = filtered_rows[0].keys()
                with open(output_csv_file, 'w', newline='', encoding='utf-8') as f:
                    writer = csv.DictWriter(f, fieldnames=headers)
                    writer.writeheader()
                    writer.writerows(filtered_rows)
                self.logger.info(f"SUCCESS! Washed interaction report saved to: {output_csv_file}")

                # Write to JSON
                self.logger.info(f"Saving {len(filtered_rows)} records to: {output_json_file}...")
                with open(output_json_file, 'w') as f:
                    json.dump(filtered_rows, f, indent=4, default=json_datetime_serializer)
                self.logger.info(f"SUCCESS! Washed interaction report saved to: {output_json_file}")

        except FileNotFoundError as e:
            self.logger.error(f"A required input file was not found for washing: {e.filename}")
        except Exception as e:
            self.logger.exception("An unexpected error occurred during washing/processing.")
        
        self.logger.info("--- Interaction Washing and Processing Complete ---")


if __name__ == "__main__":
    print("Script started.")
    try:
        exporter = GenesysExporter(config_path='config.json')
        exporter.export_users()
        exporter.export_queues()
        exporter.export_interactions()
        exporter.wash_and_process_interactions()
    except (FileNotFoundError, ValueError, ApiException) as e:
        print(f"\nAn error occurred during initialization. Check process.log for details.")
    except Exception as e:
        logging.getLogger().exception("An unexpected top-level error occurred.")
        print(f"\nAn unexpected error occurred. Check process.log for details.")
    finally:
        print("Script finished.")