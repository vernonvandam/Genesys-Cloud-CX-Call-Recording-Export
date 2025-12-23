import json
import os
import logging
import time
import PureCloudPlatformClientV2
from PureCloudPlatformClientV2.rest import ApiException

class GenesysDeletionVerifier:
    def __init__(self, config_path='config.json', job_ids_file='export/delete_batch_job_ids.json'):
        self.logger = self._setup_logging()
        self.logger.info("GenesysDeletionVerifier instance created.")
        self.config = self._load_config(config_path)
        self.api_client = self._authenticate_and_get_client()
        self.recording_api = PureCloudPlatformClientV2.RecordingApi(self.api_client)
        self.job_ids_file = job_ids_file

    def _setup_logging(self):
        log_filename = "process.log"
        logger = logging.getLogger("GenesysDeletionVerifier")
        logger.setLevel(logging.INFO)
        if logger.hasHandlers():
            logger.handlers.clear()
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

    def verify_deletion_job(self):
        self.logger.info("--- Starting Deletion Job Verification ---")
        if not os.path.exists(self.job_ids_file):
            self.logger.error(f"Job ID file not found: {self.job_ids_file}")
            return

        with open(self.job_ids_file, 'r') as f:
            job_data = json.load(f)
            job_id = job_data.get("job_id")

        if not job_id:
            self.logger.error("No job_id found in the job ID file.")
            return

        self.logger.info(f"Polling deletion job status for Job ID: {job_id}")
        poll_count = 0
        while True:
            poll_count += 1
            try:
                response = self.recording_api.get_recording_job(job_id)
                status = response.state
                self.logger.info(f"[Poll {poll_count}] Job {job_id} status: {status}")
                if status == "READY":
                    self.logger.info(f"Deletion job {job_id} completed successfully.")
                    rq = response.recording_jobs_query
                    if rq:
                        self.logger.info(f"Action: {rq.action}")
                        self.logger.info(f"Action Date: {rq.action_date}")
                    self.logger.info(f"Total Conversations: {response.total_conversations}")
                    self.logger.info(f"Total Failed Recordings: {response.total_failed_recordings}")
                    self.logger.info(f"Total Processed Recordings: {response.total_processed_recordings}")
                    self.logger.info(f"Total Recordings: {response.total_recordings}")
                    self.logger.info(f"Total Skipped Recordings: {response.total_skipped_recordings}")
                    break
                elif status == "Failed":
                    self.logger.warning(f"Deletion job {job_id} failed.")
                    break
                time.sleep(20)
            except ApiException as e:
                self.logger.error(f"API error polling job {job_id}: {e.body}")
                break
            except Exception as e:
                self.logger.exception(f"Unexpected error polling job {job_id}")
                break

        self.logger.info("--- Deletion Job Verification Complete ---")


if __name__ == "__main__":
    print("Script started.")
    try:
        verifier = GenesysDeletionVerifier(config_path='config.json')
        verifier.verify_deletion_job()

    except (FileNotFoundError, ValueError, ApiException) as e:
        print("\nAn error occurred during initialization. Check process.log for details.")
    except Exception as e:
        logging.getLogger().exception("An unexpected top-level error occurred.")
        print("\nAn unexpected error occurred. Check process.log for details.")
    finally:
        print("Script finished.")
