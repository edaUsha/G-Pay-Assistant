# GPay Assistant

## Problem Statement

Many users are not comfortable navigating technology in many sectors. Users communicating through LLMs and resolving their queries is becoming common. This is why I've made GPay Assistant.&#x20;

A peer-to-peer payment assistant that allows users to check account balances, view transaction history and initiate payments through conversations.

The project combines a Flask application, an LLM-powered agent(Groq) and the Model Context Protocol (MCP) to connect conversational AI with backend banking operations.

> **Note:** This is an educational demonstration using mock banking data. It is not connected to real bank accounts or payment networks.

## Features

- **User Authentication:** Register and log in to individual mock accounts.
- **Balance Inquiry:** Check account balances using the application or AI assistant.
- **Transaction History:** Retrieve recent transaction records.
- **AI Interaction:** Understand natural-language requests through an LLM.
- **MCP Integration:** Connect the AI agent to backend operations through MCP tools.
- **Peer-to-Peer Payments:** Initiate transfers between registered mock users.
- **Rule-Based Validation:** Validate recipient details, account balances and transaction amounts.
- **Multi-Level Payment Confirmation:** Apply different confirmation requirements based on transaction amount.
- **Simulated OTP Verification:** Require OTP verification for high-value transactions.
- **Transaction Records:** Update account balances and maintain transaction history after successful payments.

## Technology Stack

| Component        | Technologies                          |
| ---------------- | ------------------------------------- |
| Backend          | Python, Flask                         |
| Database         | SQLite                                |
| AI Agent         | Python, LLM                           |
| LLM Provider     | Groq                                  |
| Tool Integration | Model Context Protocol (MCP), FastMCP |
| Frontend         | HTML, CSS                             |
| Authentication   | Flask Sessions, Password Hashing      |

## How It Works

1. The user logs into the application.
2. The user interacts with the interface or AI assistant.
3. The AI agent interprets the request.
4. The agent invokes the appropriate MCP tool.
5. The backend validates the requested operation.
6. For payments, the system applies rule-based checks and the required confirmation process.
7. Successful transactions update account balances and transaction records.

## Payment Security Workflow

The application uses different confirmation levels based on the transaction amount:

- **Below ₹25,000:** Direct payment execution after validation.
- **₹25,000–₹1,00,000:** User confirmation required.
- **Above ₹1,00,000:** User confirmation, simulated OTP verification and final confirmation required.

The backend also validates transaction ownership, account balances and transaction states before execution.

## Project Structure

The project is organized into separate components for the Flask application, AI agent, MCP server, database operations and frontend templates.
```bash
GPay Assistant
├───.vscode
│       settings.json
│       
├───ai_agent
│   │   agent.py
│   │   llm.py
│   │   __init__.py
│   │   
│   └───__pycache__
│           agent.cpython-311.pyc
│           llm.cpython-311.pyc
│           __init__.cpython-311.pyc
│           
├───data
│       pending_transactions.db
│       simulated_otp.log
│       transactions.csv
│       users.csv
│       
├───mcp_client
│   │   client.py
│   │   __init__.py
│   │   
│   └───__pycache__
│           client.cpython-311.pyc
│           __init__.cpython-311.pyc
│           
├───mcp_server
│   │   server.py
│   │   tools.py
│   │   __init__.py
│   │   
│   └───__pycache__
│           server.cpython-311.pyc
│           tools.cpython-311.pyc
│           __init__.cpython-311.pyc
│           
├───transaction_service.py
│       
├───templates
│       index.html
│       ledger_view.html
│       
└───__pycache__
        ledger.cpython-311.pyc
        model.cpython-311.pyc
        transaction_service.cpython-311.pyc
```


## Design Idea
<img width="638" height="382" alt="Screenshot 2026-11-30 172210" src="https://github.com/user-attachments/assets/bdf59730-7f89-4bf2-8671-b8a62bfd217e" />

<img width="815" height="395" alt="Screenshot 2026-11-30 173358" src="https://github.com/user-attachments/assets/db7e1b82-bc04-488a-b47b-36b884c2fde6" />



### AI and MCP Security

- **Restricted Tool Access:** The LLM is exposed to only three permitted MCP tools: `check_balance()`, `get_transaction_history()`, and `create_payment()`.
- **Controlled Payment Operations:** Sensitive tools requiring payment confirmation, OTP verification and final payment execution are not directly exposed to the LLM.
- **User Identity Isolation:** Flask authenticates the user and passes the authenticated `user_id` to the Python AI agent.
- **Secure Identity Injection:** The Python agent injects the authenticated `user_id` into MCP tool arguments instead of allowing the LLM to provide or select a user identity.
- **Controlled Tool Execution:** The LLM selects an appropriate permitted tool, while the Python agent validates the tool call and manages its execution.
- **Backend Authorization:** MCP tools use the authenticated user identity to retrieve or modify the corresponding account data, with transaction ownership checks where required.
- **Controlled AI Responses:** MCP tool results are returned through the Python agent to the LLM, which generates a natural-language response for the user.


### Secrets Management

- API keys and application secrets are stored in environment variables.
- Sensitive configuration files are excluded from version control through `.gitignore`.

### Privacy Considerations

- The LLM is not given unrestricted access to the application's database.
- Passwords and OTP secrets are not intended to be exposed to the LLM.
- Information returned by authorized MCP tools may be processed by the configured LLM provider to generate responses.
- The project uses mock banking data and is intended for educational demonstration purposes.


## Future Improvements

- Voice-based interaction.
- Improved multilingual conversational support.
- Enhanced user experience and accessibility.
- Additional transaction monitoring capabilities.

## Disclaimer

GPay Assistant is a prototype developed for learning and demonstration purposes. All accounts, balances, transactions and OTP operations are simulated. It should not be used for real financial transactions.

## Installation and Setup

### Prerequisites

- Python 3.10 or later
- Ollama installed locally
- A Groq API key

### 1. Clone the repository

```bash
git clone <your-github-repository-url>
cd "GPay Assistant"
```

### 2. Install dependencies

```bash
pip install -r requirements.txt
```

### 3. Configure environment variables

Create a `.env` file in the project root and configure the required environment variables:

- `GROQ_API_KEY`
- `SECRET_KEY`
- `G_PAY_SECRET_KEY`

Use your own generated secret values. Never commit your `.env` file.

### 4. Start the application

```bash
python app.py
```

