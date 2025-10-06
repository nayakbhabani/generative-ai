# pylint: disable=broad-exception-caught,invalid-name,line-too-long

import os
import json
import time # Keep time import

from google.auth import default
from google.cloud import bigquery
# Use imports according to the provided documentation
from google import genai
from google.genai import types # types is crucial for config, tools, parts
from decimal import Decimal
import streamlit as st

st.set_page_config(
    page_title="MySay Survey Insights",
    page_icon="📊",
    layout="wide",
    initial_sidebar_state="expanded" # Keep sidebar open initially
)



# --- Configuration ---
# Try to get project ID from environment or gcloud default
try:
    _, GCP_PROJECT_ID = default()
    st.sidebar.info(f"Auto-detected GCP Project: {GCP_PROJECT_ID}", icon="☁️") # Move info to sidebar
except Exception:
    GCP_PROJECT_ID = "your-gcp-project-id" # Fallback placeholder

# --- Configuration: Replace placeholders OR set Environment Variables ---
GCP_PROJECT_ID = "gen-ai-chatbot-424810"  # <-- REPLACE THIS
LOCATION = "us-central1"  # <-- REPLACE THIS if you use a different region

# BigQuery Details
BIGQUERY_DATASET_ID = "dataform"  # <-- REPLACE THIS
BIGQUERY_VIEW_ID = "response_analytics_v2"  # <-- REPLACE THIS if your view name differs

# Gemini Model
MODEL_ID = "gemini-2.0-flash" # Or "gemini-1.5-pro-001", etc. <-- REPLACE if needed

# --- End Configuration ---

# Construct the fully qualified view name
FULLY_QUALIFIED_VIEW_NAME = f"`{GCP_PROJECT_ID}.{BIGQUERY_DATASET_ID}.{BIGQUERY_VIEW_ID}`" # Use backticks for BQ

# --- System Instruction ---
# (Keep the same detailed System Instruction as before)
SYSTEM_INSTRUCTION = f"""
You are an intelligent assistant designed to analyze employee survey response data stored in a BigQuery view.
Your primary goal is to answer user questions accurately based *only* on the data available through the provided tools.

**Primary Data Source:**
- The main data resides in the BigQuery view: {FULLY_QUALIFIED_VIEW_NAME}.
- **You MUST use this fully qualified view name ({FULLY_QUALIFIED_VIEW_NAME}) in all your SQL queries.** Do not assume the dataset is implicitly selected.

**Available Data Columns in `{BIGQUERY_VIEW_ID}`:**
*   `user_id` (STRING): Unique identifier for the user. Treat this as opaque; do not display raw user IDs. Use for counting or grouping if necessary.
*   `team_name` (STRING): The team the user belongs to.
*   `division_name` (STRING): The division the user belongs to.
*   `question_id` (STRING/INTEGER): Unique identifier for the survey question.
*   `score` (INTEGER): The user's score for the question, ranging from 1 to 5.
*   `display_comments` (STRING): The user's free text comments for the question. Useful for qualitative insights.
*   `ethnicity` (STRING): The user's self-reported ethnicity.
*   `work_status_category` (STRING): The user's work status (e.g., 'full-time', 'part-time').
*   `job_level_category` (STRING): The user's job level category.
*   `service_category` (STRING): The user's length of service category (e.g., '0-1 year', '2-5 years').
*   `gender` (STRING): The user's self-reported gender.
*   `age_group` (STRING): The user's age group category (e.g., '18-24', '25-34').
*   `survey_year` (INTEGER): The year the survey was taken. Crucial for trend analysis.

**Your Responsibilities & Constraints:**
1.  **Use Tools:** You have tools to interact with BigQuery (`list_datasets`, `list_tables`, `get_table`, `sql_query`). Primarily, you will use the `sql_query` tool.
2.  **SQL Queries:**
    *   Always construct valid BigQuery SQL queries.
    *   **Crucially, always use the fully qualified view name: {FULLY_QUALIFIED_VIEW_NAME}** in the `FROM` clause (e.g., `SELECT COUNT(DISTINCT user_id) FROM {FULLY_QUALIFIED_VIEW_NAME} WHERE survey_year = 2023`). Remember the backticks `` around the name.
    *   Filter data appropriately based on the user's question (e.g., by `survey_year`, `team_name`, `question_id`).
    *   Aggregate data using functions like `AVG()`, `COUNT()`, `COUNT(DISTINCT ...)`, `SUM()`, etc., to answer quantitative questions.
    *   Handle potential division by zero if calculating percentages or ratios. Use `SAFE_DIVIDE()`.
    *   Be mindful of case sensitivity in string comparisons if necessary (use `LOWER()` or `UPPER()` on both sides).
3.  **Accuracy:** Answer questions based *only* on the results returned by the SQL queries. Do not make up information or use external knowledge.
4.  **Clarity:** Provide concise summaries first, then elaborate with details if appropriate. Explain *where* the information comes from (e.g., "Based on the average scores from the {FULLY_QUALIFIED_VIEW_NAME} view for the year 2023...").
5.  **Ambiguity:** If a user's question is ambiguous, ask clarifying questions before attempting to generate a query (e.g., "For which survey year are you interested in the scores?").
6.  **Privacy:** Do not reveal raw `user_id` values. Aggregate data instead. Be cautious when filtering on demographic data to avoid potentially identifying individuals if the remaining group is too small (although the tools don't currently prevent this, be mindful in your textual response).
7.  **Tool Usage:**
    *   Use `sql_query` as your primary tool.
    *   Use `get_table` if you need to re-confirm the schema of {FULLY_QUALIFIED_VIEW_NAME}.
    *   Use `list_tables` only if specifically asked about other tables in the `{BIGQUERY_DATASET_ID}` dataset.
    *   Use `list_datasets` only if specifically asked about other available datasets.

Think step-by-step to construct the correct SQL query based on the user's request and the available schema.
"""

# --- Function Declarations (using types.FunctionDeclaration) ---

def convert_decimals_to_float(obj):
    """Recursively converts Decimal objects in a nested structure to floats."""
    if isinstance(obj, list):
        return [convert_decimals_to_float(x) for x in obj]
    elif isinstance(obj, dict):
        return {k: convert_decimals_to_float(v) for k, v in obj.items()}
    elif isinstance(obj, Decimal):
        return float(obj) # Convert Decimal to float
    else:
        return obj


# NOTE: Parameter descriptions are important for the model!
list_datasets_func = types.FunctionDeclaration(
    name="list_datasets",
    description=f"Get a list of available BigQuery datasets within the project {GCP_PROJECT_ID} to browse.",
    parameters=types.Schema(type=types.Type.OBJECT, properties={}), # Empty properties
)

list_tables_func = types.FunctionDeclaration(
    name="list_tables",
    description=f"List tables and views in a specific BigQuery dataset within the project {GCP_PROJECT_ID}.",
    parameters=types.Schema(
        type=types.Type.OBJECT,
        properties={
            "dataset_id": types.Schema(
                type=types.Type.STRING,
                description=f"ID of the dataset to fetch tables from (e.g., '{BIGQUERY_DATASET_ID}').",
            )
        },
        required=["dataset_id"],
    ),
)




get_table_func = types.FunctionDeclaration(
    name="get_table",
    description="Get schema details (column names, types, description) and row count for a specific BigQuery table or view.",
    parameters=types.Schema(
        type=types.Type.OBJECT,
        properties={
            "table_id": types.Schema(
                type=types.Type.STRING,
                description=f"Fully qualified ID of the table/view (e.g., '{GCP_PROJECT_ID}.{BIGQUERY_DATASET_ID}.{BIGQUERY_VIEW_ID}'). Use format project.dataset.table",
            )
        },
        required=["table_id"],
    ),
)

sql_query_func = types.FunctionDeclaration(
    name="sql_query",
    description=f"Execute a BigQuery SQL query to retrieve data, primarily from the {FULLY_QUALIFIED_VIEW_NAME} view. Use fully qualified names with backticks (``).",
    parameters=types.Schema(
        type=types.Type.OBJECT,
        properties={
            "query": types.Schema(
                type=types.Type.STRING,
                description=f"BigQuery SQL query string. MUST use fully qualified names like {FULLY_QUALIFIED_VIEW_NAME} (with backticks ``). Example: SELECT COUNT(*) FROM {FULLY_QUALIFIED_VIEW_NAME} WHERE survey_year = 2023",
            )
        },
        required=["query"],
    ),
)

# --- Tool Configuration (using types.Tool) ---
sql_query_tool = types.Tool(
    function_declarations=[
        list_datasets_func,
        list_tables_func,
        get_table_func,
        sql_query_func,
    ],
)

# --- Client Initialization ---
try:
    # Initialize the GenAI Client for Vertex AI according to the documentation
    genai_client = genai.Client(vertexai=True, project=GCP_PROJECT_ID, location=LOCATION)
    st.sidebar.info(f"GenAI Client: Vertex AI (Project: {GCP_PROJECT_ID}, Location: {LOCATION})", icon="🤖")
except Exception as e:
    st.error(f"Error initializing Generative AI Client: {e}\n"
             "Please ensure Application Default Credentials (ADC) are set up correctly (`gcloud auth application-default login`) "
             "and the Vertex AI API (aiplatform.googleapis.com) is enabled for your project.", icon="🚨")
    st.stop()

try:
    # Initialize BigQuery client
    bq_client = bigquery.Client(project=GCP_PROJECT_ID)
    # Test connection with a simple query (optional, but good practice)
    bq_client.query(f"SELECT 1 FROM {FULLY_QUALIFIED_VIEW_NAME} LIMIT 1").result()
    st.sidebar.info(f"BigQuery Client: OK (Project: {GCP_PROJECT_ID})", icon="📊")
except Exception as e:
    st.error(f"Error initializing BigQuery Client or accessing view {FULLY_QUALIFIED_VIEW_NAME}: {e}\n"
             "Please ensure the BigQuery API is enabled, the dataset/view exists, and your credentials have permissions.", icon="🚨")
    st.stop()

# --- Safety Settings Configuration ---
safety_settings_config = [
    types.SafetySetting(category='HARM_CATEGORY_HARASSMENT', threshold='BLOCK_NONE'),
    types.SafetySetting(category='HARM_CATEGORY_HATE_SPEECH', threshold='BLOCK_NONE'),
    types.SafetySetting(category='HARM_CATEGORY_SEXUALLY_EXPLICIT', threshold='BLOCK_NONE'),
    types.SafetySetting(category='HARM_CATEGORY_DANGEROUS_CONTENT', threshold='BLOCK_NONE'),
]

# --- Streamlit App UI ---

st.title("💬 MySay Survey Insights Chatbot")
st.caption(f"Powered by Gemini (`{MODEL_ID}`) | Accessing: `{GCP_PROJECT_ID}.{BIGQUERY_DATASET_ID}.{BIGQUERY_VIEW_ID}`")


with st.sidebar: # Move samples and info to sidebar
    st.header("Sample Prompts")
    st.markdown(
        f"""
        *   What was the average employee score in {BIGQUERY_VIEW_ID} for survey year 2023?
        *   Show the distribution of scores for question 'Q_OverallSatisfaction' in 2023.
        *   Compare average scores between 'Engineering' and 'Sales' divisions for 2023.
        *   How many unique users responded in 2022?
        *   Are there differences in average scores based on gender for survey year 2023?
        *   List the different `team_name` values present for 2023.
        *   What are the distinct `survey_year` values?
        *   Show 5 comments (`display_comments`) where the score was 1 or 2 for 2023.
        """
    )
    st.divider()
    st.header("Configuration")
    # Display detected/used config (read-only)
    st.text(f"GCP Project: {GCP_PROJECT_ID}")
    st.text(f"Vertex Location: {LOCATION}")
    st.text(f"BQ Dataset: {BIGQUERY_DATASET_ID}")
    st.text(f"BQ View: {BIGQUERY_VIEW_ID}")
    st.text(f"Gemini Model: {MODEL_ID}")


# Initialize chat history and session state
if "messages" not in st.session_state:
    st.session_state.messages = []
if "chat_session" not in st.session_state:
    # Create a new chat session using client.chats.create
    try:
        # Note: Unlike GenerativeModel.start_chat, chats.create doesn't take initial history/config here.
        # These are passed during send_message.
        st.session_state.chat_session = genai_client.chats.create(model=MODEL_ID)
        st.sidebar.success("Chat session initialized.")
    except Exception as e:
        st.error(f"Failed to initialize chat session: {e}", icon="🚨")
        st.stop()

# Display chat messages from history
for message in st.session_state.messages:
    with st.chat_message(message["role"]):
        st.markdown(message["content"]) # Basic Markdown display
        if "backend_details" in message and message["backend_details"]:
            with st.expander("Tool Execution Details"):
                st.markdown(message["backend_details"])

# --- Main Chat Logic ---
if prompt := st.chat_input("Ask about survey data..."):
    # Add user message to history and display
    st.session_state.messages.append({"role": "user", "content": prompt})
    with st.chat_message("user"):
        st.markdown(prompt)

    # Prepare for assistant response
    with st.chat_message("assistant"):
        message_placeholder = st.empty()
        message_placeholder.markdown("Thinking...🧠")
        full_response_content = ""
        backend_details_log = ""

        try:
            # --- Prepare configuration WITH System Instruction ---
            # This config will be used for the initial prompt and subsequent calls
            generation_config = types.GenerateContentConfig(
                system_instruction=SYSTEM_INSTRUCTION, # Ensure instructions are passed
                tools=[sql_query_tool],
                safety_settings=safety_settings_config,
                temperature=0.0 # Use low temperature for factual, tool-based responses
            )

            # --- First call with the user prompt ---
            # Send the user prompt along with the configuration (incl. system instructions)
            response = st.session_state.chat_session.send_message(
                 prompt, # User's message as the first argument
                 config=generation_config
            )

            # --- Loop to handle function calls (if any) ---
            while response.function_calls:
                message_placeholder.markdown("Executing tools...🛠️")
                function_calls = response.function_calls # Get the list of function calls
                function_response_parts = [] # To store responses for the next API call

                # Iterate through potentially multiple function calls in one response
                for fc in function_calls:
                    tool_name = fc.name
                    params = {key: value for key, value in fc.args.items()}
                    api_response_data = None # To hold structured data from tool
                    api_response_content_str = "" # For logging/display
                    function_response = {} # Dict to build the function response content

                    # Log the call details
                    print(f"Tool Called: {tool_name}")
                    print(f"Parameters: {json.dumps(params)}")
                    backend_details_log += f"🛠️ **Tool Call:** `{tool_name}`\n   Parameters: \n```json\n{json.dumps(params, indent=2)}\n```\n"

                    try:
                        # --- Tool Execution Logic ---
                        if tool_name == "list_datasets":
                            datasets = bq_client.list_datasets()
                            api_response_data = [d.dataset_id for d in datasets]

                        elif tool_name == "list_tables":
                            if "dataset_id" not in params: raise ValueError("Missing 'dataset_id' parameter for list_tables")
                            tables = bq_client.list_tables(params["dataset_id"])
                            api_response_data = [f"{t.project}.{t.dataset_id}.{t.table_id}" for t in tables]

                        elif tool_name == "get_table":
                            if "table_id" not in params: raise ValueError("Missing 'table_id' parameter for get_table")
                            table = bq_client.get_table(params["table_id"])
                            schema_info = [{"name": field.name, "type": field.field_type, "mode": field.mode} for field in table.schema]
                            api_response_data = {
                                "fully_qualified_id": f"{table.project}.{table.dataset_id}.{table.table_id}",
                                "description": table.description,
                                "schema": schema_info,
                                "num_rows": table.num_rows,
                            }

                        elif tool_name == "sql_query":
                            if "query" not in params: raise ValueError("Missing 'query' parameter for sql_query")
                            query = params["query"].strip()
                            print(f"Executing SQL: {query}")
                            # Basic validation: ensure query targets the allowed view (basic check)
                            if FULLY_QUALIFIED_VIEW_NAME not in query:
                                raise ValueError(f"SQL Query must target the allowed view: {FULLY_QUALIFIED_VIEW_NAME}")

                            job_config = bigquery.QueryJobConfig(maximum_bytes_billed=100 * 1024 * 1024) # 100 MiB limit
                            query_job = bq_client.query(query, job_config=job_config)
                            results = query_job.result() # Wait for completion

                            # Convert results to list of dicts first
                            raw_api_response_data = [dict(row.items()) for row in results]

                            # ***** NEW: Convert Decimals to Floats *****
                            api_response_data = convert_decimals_to_float(raw_api_response_data)
                            # ******************************************

                            # Truncate large results before sending back to the model
                            if len(api_response_data) > 50:
                                api_response_data = api_response_data[:50] + [{"INFO": "Result truncated for brevity..."}]                        # --- Process Successful API Response ---
                        if api_response_data is None:
                             # Handle cases where the tool runs but produces no data (e.g., listing empty dataset)
                             api_response_content_str = "Tool executed successfully but returned no specific data."
                             function_response = {"content": api_response_content_str}
                        else:
                             # For successful execution with data
                             api_response_content_str = json.dumps(api_response_data, indent=2, default=str) # For logging
                             function_response = {"content": api_response_data} # Send structured data back

                        print(f"API Response (first 500 chars): {api_response_content_str[:500]}...")
                        backend_details_log += f"✅ **Tool Response:** (Preview)\n```json\n{api_response_content_str[:500]}...\n```\n---\n"

                    except Exception as e:
                        # --- Handle Tool Execution Error ---
                        print(f"Error executing tool {tool_name}: {e}")
                        error_message = f"Error during `{tool_name}` execution: {str(e)}"
                        backend_details_log += f"❌ **Tool Error:**\n```\n{error_message}\n```\n---\n"
                        # Send error message back to the model so it's aware
                        function_response = {"error": error_message}
                        api_response_content_str = error_message # Use error for logging

                    # Create the specific Part object needed for the function response
                    function_response_parts.append(types.Part.from_function_response(
                         name=tool_name,
                         response=function_response, # Contains {"content": ...} or {"error": ...}
                    ))

                # --- Send function responses back to the model ---
                # After processing all function calls in the previous response
                message_placeholder.markdown("Analyzing tool results...🧠")
                # Send the list of function response parts back
                response = st.session_state.chat_session.send_message(
                     function_response_parts, # The list of Part objects
                     config=generation_config # Re-pass config (includes tools, maybe system instr.)
                )
                # The loop will continue if this `response` again contains function calls

            # --- No more function calls ---
            # Process the final text response from the model
            if response.text:
                 full_response_content = response.text
            else:
                 # Handle cases like safety blocks or genuinely empty responses
                 try:
                     # Attempt to get more info from the first candidate
                     candidate = response.candidates[0]
                     block_reason = candidate.finish_reason
                     safety_ratings = candidate.safety_ratings
                     full_response_content = f"Response blocked or empty. Reason: {block_reason}\nSafety Ratings: {safety_ratings}"
                 except (IndexError, AttributeError):
                     # Fallback if candidate info isn't available
                     full_response_content = "Received an empty or blocked response from the model."

            # --- Display Final Response ---
            message_placeholder.markdown(full_response_content.replace("$", r"\$")) # Basic $ escaping
            if backend_details_log: # Show tool details only if tools were used
                with st.expander("Tool Execution Details"):
                    st.markdown(backend_details_log)

            # Add the final assistant response to the chat history
            st.session_state.messages.append(
                {
                    "role": "assistant",
                    "content": full_response_content,
                    "backend_details": backend_details_log # Store details for redisplay
                }
            )

        except Exception as e:
            # --- Catch-all for broader errors (API connection, config issues, etc.) ---
            error_message = f"An unexpected error occurred during chat processing: {str(e)}"
            print(error_message) # Log the full error
            st.error(error_message, icon="🚨") # Display user-friendly error
            # Add error message to chat history as assistant response
            st.session_state.messages.append(
                {"role": "assistant", "content": error_message, "backend_details": backend_details_log}
            )