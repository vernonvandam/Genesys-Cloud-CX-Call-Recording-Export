# Genesys Cloud Interaction Export and Download Scripts

This repository contains two Python scripts designed to interact with the Genesys Cloud API to export and download interaction data and recordings.

1.  **Exports All Active Users:** Fetches all active users and saves their ID, name, and email to `export/export_raw_all_users.json`.
2.  **Exports All Queues:** Fetches all queues and saves their ID and name to `export/export_raw_all_queues.json`.
3.  **Creates Filtered ("Washed") Lists:** Based on lists of emails and queue names in `config.json`, it creates filtered lists: `export/export_washed_all_users.json` and `export/export_washed_all_queues.json`.
4.  **Exports Interaction Details:** Submits an asynchronous job to export all conversation details for a specified time interval from `config.json`. It saves the complete, raw data to `export/export_raw_interactions.json`.
5.  **Processes and Filters Interactions:** It then "washes" the raw interaction data, filtering for conversations that were handled by an agent from the washed user list **and** in a queue from the washed queue list.
6.  **Generates Final CSV Report:** The final, filtered data is saved to a timestamped CSV file (e.g., `export/washed_interactions_YYYYMMDD_HHMMSS.csv`), ready for analysis in Excel or other tools.
7.  **Generates processing JSON:** The final list of interactions `export/washed_interactions.json`that will be used in the export processes.
8.  **Created recording export batch jobs:** Based on the final list of interactions json, the recording are batched in groups of 100 for downloading.
9.  **Exports all interaction metadata:** Stored in the storage/exports folder by `{interaction_id}_{start_date}.json`.
10. **Exports recordings:** Audio files are stored in the storage/exports folder and stored in the ogg OPUS format.

## Contents
- **01_export_interactions_by_queue_by_user_by_date 2.py**
Exports users, queues, and interactions from Genesys Cloud and processes them into a filtered dataset.

- **02_download_interactions.py**
Downloads metadata and audio recordings for the processed interactions and logs the results.

- **03_delete_interactions.py**
Set the delete date to a future delete date for all audio recordings from the previous download process.

- **04_verify_deletion.py**
Verify that the audio recording have been marked as deleted after the delete date has passed.

## Installation
### Prerequisites
-   Python 3.x
-   An active Genesys Cloud organization.
-   An OAuth Client created in your Genesys Cloud organization with the **Client Credentials** grant type. This client must have permissions to read user, queue, and analytics data. Required permissions include:
    -   `analytics:conversationDetail:view`
    -   `routing:queue:view`
    -   `directory:user:view`

### Dependencies
Install required packages using pip:
```bash
pip install PureCloudPlatformClientV2
```

## Configuration
Create a file named config.json in the root directory. This file should contain your Genesys Cloud credentials and filtering parameters. Example:
```json
{
  "GENESYS_CLOUD_CLIENT_ID": "your-oauth-client-id-here",
  "GENESYS_CLOUD_CLIENT_SECRET": "your-oauth-client-secret-here",
  "GENESYS_CLOUD_REGION": "ap_southeast_2",
  "EMAIL_ADDRESSES": [
    "agent1@example.com",
    "agent2@example.com",
    "manager@example.com"
  ],
  "QUEUE_NAMES": [
    "Sales_Queue_1",
    "Support_Tier_2",
    "Billing_Inbound"
  ],
  "INTERVAL": "2024-09-01T00:00:00.000Z/2024-09-02T00:00:00.000Z",
  "DELETE_DAYS_IN_FUTURE": 20
}
```
## Usage
### Step 1: Export Interactions
Run the first script to export users, queues, and interactions:

```bash
python "01_export_interactions_by_queue_by_user_by_date 2.py"
```
This will generate:
-   **`export_raw_all_users.json`**: A complete list of all active users in the organization.
-   **`export_raw_all_queues.json`**: A complete list of all queues.
-   **`export_raw_interactions.json`**: The complete, detailed JSON data for every conversation in the specified interval.
-   **`export_washed_all_users.json`**: A filtered list of users whose emails match the `EMAIL_ADDRESSES` in `config.json`.
-   **`export_washed_all_queues.json`**: A filtered list of queues whose names match the `QUEUE_NAMES` in `config.json`.
-   **`washed_interactions_YYYYMMDD_HHMMSS.csv`**: The final, processed report. This CSV file contains only the interactions that match both the washed user and washed queue lists.
-   **`washed_interactions.json`**: The final, processed list of interactions. This JSON file contains only the interactions that match both the washed user and washed queue lists and will be used in further processing.

### Step 2: Download Recordings
Run the second script to download metadata and audio recordings:
```bash
python "python 02_download_interactions.py"
```
This will generate:
- Metadata files in export/storage/
- Audio files in .ogg format
- downloaded_recordings_<timestamp>.csv
- download_audio_batch_job_ids.json

### Step 3: Delete Recordings
This is dependant on step 1 & 2 to be completed. Update the DELETE_DAYS_IN_FUTURE to a future date.
Run the third script to set the delete date to a future date:
```bash
python "03_delete_interactions.py"
```
This will:
- Set the delete date to a future date that will be action by a backend ETL process within Genesys.
- Updated the log file with the outcome of the updates

### Step 4: Verify delete status
After the future delete date has passed.
Run the fourth sript to verify the status of the audio files:
```bash
python "04_verify_deletion.py"
```
This will:
- Updated the log file with the status of the interactions included int eh delete process.

## Logs
Both scripts generate a process.log file for detailed logging of operations and errors.
