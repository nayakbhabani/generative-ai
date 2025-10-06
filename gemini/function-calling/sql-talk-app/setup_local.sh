#!/usr/bin/env bash

# --- Configuration ---
# Adjust VENV_DIR if you prefer a different virtual environment directory name
VENV_DIR=".venv"
# Adjust PYTHON_COMMAND if your python executable is named differently (e.g., python)
PYTHON_COMMAND="python3"
REQUIREMENTS_FILE="requirements.txt"

# --- Pre-checks ---
echo "Performing pre-checks..."

# Check if gcloud is installed
if ! command -v gcloud &> /dev/null; then
    echo "Error: gcloud command could not be found."
    echo "Please install the Google Cloud SDK and authenticate:"
    echo "https://cloud.google.com/sdk/docs/install"
    exit 1
fi

# Check if Python command exists
if ! command -v $PYTHON_COMMAND &> /dev/null; then
    echo "Error: $PYTHON_COMMAND command could not be found."
    echo "Please install Python 3."
    exit 1
fi

# Check if requirements file exists
if [ ! -f "$REQUIREMENTS_FILE" ]; then
    echo "Error: $REQUIREMENTS_FILE not found in the current directory."
    exit 1
fi

echo "Pre-checks passed."
echo ""

# --- GCP Service Enablement ---
echo "Ensuring necessary Google Cloud services are enabled..."
echo "This requires you to be authenticated with gcloud and have permissions."

# Enable Vertex AI API (if your app uses it)
# If your app ONLY uses BigQuery, you can comment this out.
gcloud services enable aiplatform.googleapis.com --quiet
if [ $? -ne 0 ]; then
    echo "Warning: Failed to enable aiplatform.googleapis.com. Check permissions or if the service name is correct."
fi

# Enable BigQuery API (essential for querying data)
gcloud services enable bigquery.googleapis.com --quiet
if [ $? -ne 0 ]; then
    echo "Error: Failed to enable bigquery.googleapis.com. This is required."
    echo "Please check your gcloud configuration and permissions."
    # Optionally exit if BigQuery is absolutely essential: exit 1
fi

echo "GCP Services checked/enabled."
echo ""


# --- Python Virtual Environment Setup ---
echo "Setting up Python virtual environment in '$VENV_DIR'..."

if [ ! -d "$VENV_DIR" ]; then
    $PYTHON_COMMAND -m venv $VENV_DIR
    echo "Virtual environment created."
else
    echo "Virtual environment '$VENV_DIR' already exists. Skipping creation."
fi

# --- Install Python Packages ---
echo "Installing Python packages from $REQUIREMENTS_FILE into the virtual environment..."
# Activate the venv temporarily just for the install command, or use the direct path to pip
"$VENV_DIR/bin/pip" install --upgrade pip
"$VENV_DIR/bin/pip" install -r $REQUIREMENTS_FILE

if [ $? -ne 0 ]; then
    echo "Error: Failed to install packages from $REQUIREMENTS_FILE."
    exit 1
fi

echo "Package installation complete."
echo ""

# --- Final Instructions ---
echo "-------------------------------------"
echo "Local Setup Complete!"
echo "-------------------------------------"
echo ""
echo "IMPORTANT:"
echo "Your Streamlit application needs to know which GCP Project ID and BigQuery Dataset ID to use."
echo "Make sure your application code (e.g., app.py) is configured to use your existing dataset."
echo "Consider using environment variables for this:"
echo "  export GCP_PROJECT='your-gcp-project-id'"
echo "  export BQ_DATASET='your_existing_bq_dataset_id'"
echo ""
echo "To run your Streamlit application:"
echo ""
echo "1. Activate the virtual environment:"
echo "   source $VENV_DIR/bin/activate"
echo ""
echo "2. (Optional) Export environment variables if your app uses them:"
echo "   export GCP_PROJECT='your-gcp-project-id'"
echo "   export BQ_DATASET='your_existing_bq_dataset_id'"
echo ""
echo "3. Run Streamlit (replace app.py if needed):"
echo "   streamlit run app.py --server.port 8080"
echo ""
echo "4. When finished, deactivate the virtual environment:"
echo "   deactivate"
echo ""