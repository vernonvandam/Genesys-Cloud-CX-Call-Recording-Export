import json
import os
import logging
import PureCloudPlatformClientV2
from PureCloudPlatformClientV2.rest import ApiException
from datetime import datetime, date, timedelta, timezone



def json_datetime_serializer(obj):
    """JSON serializer for objects not serializable by default json code"""
    if isinstance(obj, (datetime, date)):
        return obj.isoformat()
    raise TypeError("Type %s not serializable" % type(obj))

class GenesysInteractionDeletion:
    """
    A class to handle deleting interaction recordings from a Genesys Cloud organization.
    """

    def __init__(self, config_path='config.json', washed_interactions_file='export/washed_interactions.json'):
        self.logger = self._setup_logging()
        self.logger.info("GenesysInteractionDeletion instance created.")
        self.config = self._load_config(config_path)
        self.api_client = self._authenticate_and_get_client()
        self.recording_api = PureCloudPlatformClientV2.RecordingApi(self.api_client)
        self.washed_interactions_file = washed_interactions_file

    def _setup_logging(self):
        log_filename = "process.log"
        logger = logging.getLogger("GenesysInteractionDeletion")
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

    def build_delete_request_body(self):
        delete_days = self.config.get("DELETE_DAYS_IN_FUTURE", 0)
        interval = self.config.get("INTERVAL", "")

        future_date = datetime.now(timezone.utc) + timedelta(days=delete_days)
        future_date_str = future_date.strftime('%Y-%m-%dT%H:%M:%S.000Z')

        if not os.path.exists(self.washed_interactions_file):
            self.logger.error(f"Washed interactions file not found: {self.washed_interactions_file}")
            return None

        with open(self.washed_interactions_file, 'r') as f:
            interactions = json.load(f)

        predicates = []
        for interaction in interactions:
            conv_id = interaction.get("Conversation ID")
            if conv_id:
                predicates.append({
                    "dimension": "conversationId",
                    "operator": "matches",
                    "value": conv_id
                })

        query_filter = PureCloudPlatformClientV2.ConversationDetailQueryFilter()
        query_filter.type = "or"
        query_filter.predicates = predicates

        conversation_query = PureCloudPlatformClientV2.ConversationQuery()
        conversation_query.interval = interval
        conversation_query.conversation_filters = [query_filter]

        body = PureCloudPlatformClientV2.RecordingJobsQuery()
        body.action_date = future_date_str
        body.action = "DELETE"
        body.screen_recording_action_date = future_date_str
        body.include_screen_recordings = True
        body.clear_export = True
        body.conversation_query = conversation_query

        return body

    def submit_delete_job(self):
        body = self.build_delete_request_body()
        if not body:
            print("Delete request body could not be constructed.")
            return
        
        try:
            api_response = self.recording_api.post_recording_jobs(body)
            # Print the response JSON body for testing
            # print(api_response)

            job_id = api_response.id
            output_path = "export/delete_batch_job_ids.json"
            os.makedirs(os.path.dirname(output_path), exist_ok=True)
            with open(output_path, "w") as f:
                json.dump({"job_id": job_id}, f, indent=4)
            print(f"Delete job ID saved to {output_path}")
        except ApiException as e:
            print("Exception when calling RecordingApi->post_recording_jobs: %s\n" % e)

if __name__ == "__main__":
    print("Script started.")
    try:
        deletion = GenesysInteractionDeletion(config_path='config.json')
        deletion.build_delete_request_body()
        deletion.submit_delete_job()

    except (FileNotFoundError, ValueError, ApiException) as e:
        print(f"\nAn error occurred during initialization. Check process.log for details.")
    except Exception as e:
        logging.getLogger().exception("An unexpected top-level error occurred.")
        print(f"\nAn unexpected error occurred. Check process.log for details.")
    finally:
        print("Script finished.")
 