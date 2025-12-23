import json
import os
import logging
import PureCloudPlatformClientV2
from PureCloudPlatformClientV2.rest import ApiException
from datetime import datetime, date


def json_datetime_serializer(obj):
    """JSON serializer for objects not serializable by default json code"""
    if isinstance(obj, (datetime, date)):
        return obj.isoformat()
    raise TypeError("Type %s not serializable" % type(obj))

class GenesysInteractionDownloader:
    """
    A class to handle downloading interaction data and recordings from a Genesys Cloud organization.
    """

    def __init__(self, config_path='config.json', washed_interactions_file='export/washed_interactions.json'):
        self.logger = self._setup_logging()
        self.logger.info("GenesysInteractionDownloader instance created.")
        self.config = self._load_config(config_path)
        self.api_client = self._authenticate_and_get_client()
        self.conversations_api = PureCloudPlatformClientV2.ConversationsApi(self.api_client)
        self.recording_api = PureCloudPlatformClientV2.RecordingApi(self.api_client)
        self.washed_interactions_file = washed_interactions_file

    def _setup_logging(self):
        log_filename = "process.log"
        logger = logging.getLogger("GenesysInteractionDownloader")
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

    def load_washed_interactions(self):
        """
        Load washed interactions from the specified JSON file.
        """
        self.logger.info(f"Loading washed interactions from {self.washed_interactions_file}...")
        if not os.path.exists(self.washed_interactions_file):
            self.logger.error(f"Washed interactions file not found: {self.washed_interactions_file}")
            return []
        
        with open(self.washed_interactions_file, 'r') as f:
            washed_interactions = json.load(f)
        
        self.logger.info(f"Loaded {len(washed_interactions)} washed interactions.")
        return washed_interactions

    def download_interaction_metadata(self):
        """
        Method to download interactions from Genesys Cloud.
        This method will fetch interaction data based on the loaded washed interactions.
        """
        self.logger.info("--- Starting Interaction Download ---")
        
        washed_interactions = self.load_washed_interactions()
        
        if not washed_interactions:
            self.logger.warning("No washed interactions to process.")
            return
        
        storage_dir = "export/storage"
        os.makedirs(storage_dir, exist_ok=True)

        for interaction in washed_interactions:
            conversation_id = interaction.get('Conversation ID')
            if not conversation_id:
                self.logger.warning("No Conversation ID found in washed interaction.")
                continue
            
            try:
                self.logger.info(f"Fetching recording metadata for Conversation ID: {conversation_id}...")
                api_response = self.recording_api.get_conversation_recordingmetadata(conversation_id)
                
                if isinstance(api_response, list):
                    self.logger.info(f"Received a list of metadata for Conversation ID: {conversation_id}. Processing each item...")
                    for metadata in api_response:
                        self._save_metadata_to_file(metadata, storage_dir, interaction)
                else:
                    self.logger.info(f"Fetched metadata for Conversation ID: {api_response.conversation_id}")
                    self._save_metadata_to_file(metadata, storage_dir, interaction)

            except ApiException as e:
                self.logger.error(f"API Error fetching metadata for Conversation ID {conversation_id}: {e.body}")
            except Exception as e:
                self.logger.exception(f"An unexpected error occurred while processing Conversation ID {conversation_id}.")

        self.logger.info("--- Interaction Download Complete ---")

    def _save_metadata_to_file(self, metadata, storage_dir, interaction):
        
        from datetime import datetime

        conversation_id = metadata.conversation_id
        start_time = metadata.start_time


         # Format start_time to: 2024-09-01_22-02-00_UTC
        dt = datetime.fromisoformat(start_time.replace('Z', '+00:00'))
        start_time_formatted = dt.strftime('%Y-%m-%d_%H-%M-%S') + '_UTC'


        filename = f"{conversation_id}_{start_time_formatted}.json"
        filepath = os.path.join(storage_dir, filename)

        # Convert metadata to dict and enrich it
        metadata_dict = metadata.to_dict()
        metadata_dict["Agent Name"] = interaction.get("Agent Name")
        metadata_dict["Queue Name"] = interaction.get("Queue Name")

        with open(filepath, 'w') as f:
            json.dump(metadata_dict, f, indent=4, default=json_datetime_serializer)
        self.logger.info(f"Saved enriched interaction to: {filepath}")

    def submit_batch_download_jobs(self):
        """
        Submit multiple batch download jobs (max 100 per request), return their job IDs,
        and optionally save them to a file.
        """
        save_to_file=True
        output_path="export/download_audio_batch_job_ids.json"

        from math import ceil

        self.logger.info("--- Starting Batch Download Job Submissions ---")

        washed_interactions = self.load_washed_interactions()
        if not washed_interactions:
            self.logger.warning("No washed interactions to process for batch jobs.")
            return []

        chunk_size = 100
        total = len(washed_interactions)
        batch_job_ids = []

        for i in range(0, total, chunk_size):
            chunk = washed_interactions[i:i + chunk_size]
            batch_request_body = {
                "batchDownloadRequestList": [
                    {"conversationId": interaction["Conversation ID"]}
                    for interaction in chunk if "Conversation ID" in interaction
                ]
            }

            try:
                self.logger.info(f"Submitting batch {i // chunk_size + 1} of {ceil(total / chunk_size)}...")
                response = self.recording_api.post_recording_batchrequests(batch_request_body)
                batch_job_id = response.id
                batch_job_ids.append(batch_job_id)
                self.logger.info(f"Batch job submitted successfully. Job ID: {batch_job_id}")
            except ApiException as e:
                self.logger.error(f"API Error during batch job submission: {e.body}")
            except Exception as e:
                self.logger.exception("Unexpected error during batch job submission.")

        # Save to file if requested
        if save_to_file and batch_job_ids:
            os.makedirs(os.path.dirname(output_path), exist_ok=True)
            with open(output_path, "w") as f:
                json.dump(batch_job_ids, f, indent=4)
            self.logger.info(f"Saved {len(batch_job_ids)} batch job IDs to {output_path}")

        return batch_job_ids

    def poll_and_update_batch_jobs(self):
        """
        Poll each batch job until complete, then update the corresponding storage files with recording results.
        """
        import time

        batch_job_ids_path = "export/download_audio_batch_job_ids.json"
        storage_dir = "export/storage"

        self.logger.info("--- Starting Batch Job Polling and File Enrichment ---")

        if not os.path.exists(batch_job_ids_path):
            self.logger.error(f"Batch job ID file not found: {batch_job_ids_path}")
            return

        with open(batch_job_ids_path, "r") as f:
            batch_job_ids = json.load(f)

        for idx, job_id in enumerate(batch_job_ids, start=1):
            self.logger.info(f"Polling batch job {idx}/{len(batch_job_ids)}: {job_id}")
            poll_count = 0
            while True:
                poll_count += 1
                try:
                    response = self.recording_api.get_recording_batchrequest(job_id)
                    status = response.status
                    self.logger.info(f"[Poll {poll_count}] Job {job_id} status: {status}")
                    if status == "Completed":
                        break
                    elif status == "Failed":
                        self.logger.warning(f"Batch job {job_id} failed.")
                        break
                    time.sleep(20)
                except ApiException as e:
                    self.logger.error(f"API error polling job {job_id}: {e.body}")
                    break
                except Exception as e:
                    self.logger.exception(f"Unexpected error polling job {job_id}")
                    break

            # Process results if completed
            if response.status == "Completed":
                updated_count = 0
                for result in response.results:
                    conversation_id = result.conversation_id
                    recording_id = result.recording_id
                    result_url = result.result_url
                    content_type = result.content_type

                    # Find the matching file
                    matching_files = [f for f in os.listdir(storage_dir) if f.startswith(conversation_id)]
                    if not matching_files:
                        self.logger.warning(f"No matching file found for conversation ID: {conversation_id}")
                        continue

                    file_path = os.path.join(storage_dir, matching_files[0])
                    try:
                        with open(file_path, "r") as f:
                            data = json.load(f)

                        # Add new fields
                        data["recordingId"] = recording_id
                        data["resultUrl"] = result_url
                        data["contentType"] = content_type

                        with open(file_path, "w") as f:
                            json.dump(data, f, indent=4, default=json_datetime_serializer)

                        self.logger.info(f"Updated file with recording info: {file_path}")
                        updated_count += 1
                    except Exception as e:
                        self.logger.exception(f"Failed to update file for conversation ID: {conversation_id}")

                # Log summary for the job
                self.logger.info(f"Job {job_id} completed: {updated_count}/{len(response.results)} recordings updated.")

    def download_audio_files_and_log(self):
        """
        Download audio files and log the download status to a timestamped CSV file in the export folder.
        Includes Conversation ID, Media Subtype, and Download Status. Allows duplicate conversation IDs.
        """
        import urllib.request
        import csv
        from datetime import datetime, timezone

        storage_dir = "export/storage"
        export_dir = "export"
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        csv_filename = f"downloaded_recordings_{timestamp}.csv"
        csv_path = os.path.join(export_dir, csv_filename)

        os.makedirs(export_dir, exist_ok=True)
        download_log = []

        if not os.path.exists(storage_dir):
            self.logger.error(f"Directory not found: {storage_dir}")
            return

        json_files = [f for f in os.listdir(storage_dir) if f.endswith(".json")]
        total_files = len(json_files)

        for index, filename in enumerate(json_files, start=1):
            json_path = os.path.join(storage_dir, filename)
            try:
                with open(json_path, "r") as f:
                    data = json.load(f)

                conversation_id = data.get("conversation_id") or data.get("conversationId")
                media_subtype = data.get("media_subtype", "")
                result_url = data.get("resultUrl")

                self.logger.info(f"Downloading audio file {index}/{total_files}: {filename}")

                if result_url:
                    audio_filename = os.path.splitext(filename)[0] + ".ogg"
                    audio_path = os.path.join(storage_dir, audio_filename)

                    try:
                        urllib.request.urlretrieve(result_url, audio_path)
                        status = "downloaded"
                    except Exception as e:
                        self.logger.error(f"Failed to download audio for {filename}: {e}")
                        status = "download failed"
                else:
                    status = "no recording url"

                    
                #    Update exported_date field
                data["exported_date"] = datetime.now(timezone.utc).isoformat()

                with open(json_path, "w") as f:
                    json.dump(data, f, indent=4)


                download_log.append({
                    "Conversation ID": conversation_id,
                    "Media Subtype": media_subtype,
                    "Download Status": status
                })

            except Exception as e:
                self.logger.exception(f"Error processing {filename}")

        # Write the CSV log
        try:
            with open(csv_path, "w", newline='', encoding="utf-8") as csvfile:
                fieldnames = ["Conversation ID", "Media Subtype", "Download Status"]
                writer = csv.DictWriter(csvfile, fieldnames=fieldnames)
                writer.writeheader()
                for entry in download_log:
                    writer.writerow(entry)
            self.logger.info(f"Download log saved to {csv_path}")
        except Exception as e:
            self.logger.exception(f"Failed to write download log to CSV: {e}")


if __name__ == "__main__":
    print("Script started.")
    try:
        downloader = GenesysInteractionDownloader(config_path='config.json')
        downloader.download_interaction_metadata()
        downloader.submit_batch_download_jobs()
        downloader.poll_and_update_batch_jobs()
        downloader.download_audio_files_and_log()

    except (FileNotFoundError, ValueError, ApiException) as e:
        print(f"\nAn error occurred during initialization. Check process.log for details.")
    except Exception as e:
        logging.getLogger().exception("An unexpected top-level error occurred.")
        print(f"\nAn unexpected error occurred. Check process.log for details.")
    finally:
        print("Script finished.")

