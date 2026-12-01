
import asyncio
import sys
import json
import copy
import re
from pathlib import Path

from ai_agent.llm import generate_response
from fastmcp import Client
from fastmcp.client.transports import StdioTransport


# --------------------------------------------------
# CONFIGURATION
# --------------------------------------------------

READ_TOOLS = {
    "check_balance",
    "get_transaction_history"
}

ALLOWED_LLM_TOOLS = {
    "check_balance",
    "get_transaction_history",
    "create_payment"
}

CONFIRMATION_WORDS = {
    "yes",
    "confirm",
    "yes confirm",
    "i confirm",
    "confirm payment",
    "proceed",
    "proceed with payment"
}

CANCELLATION_WORDS = {
    "cancel",
    "stop",
    "cancel payment",
    "stop payment"
}


# --------------------------------------------------
# TOOL CONVERSION
# --------------------------------------------------

def convert_mcp_tools_to_ollama(mcp_tools):

    ollama_tools = []

    for tool in mcp_tools:

        # Only expose read tools and payment initiation to Qwen.
        if tool.name not in ALLOWED_LLM_TOOLS:
            continue

        parameters = copy.deepcopy(tool.input_schema)

        # The LLM must never choose the authenticated user ID.
        if "user_id" in parameters.get("properties", {}):
            parameters["properties"].pop("user_id")

        parameters["required"] = [
            field
            for field in parameters.get("required", [])
            if field != "user_id"
        ]

        tool_definition = {
            "type": "function",
            "function": {
                "name": tool.name,
                "description": tool.description or "",
                "parameters": parameters
            }
        }

        ollama_tools.append(tool_definition)

    return ollama_tools


# --------------------------------------------------
# HELPER FUNCTIONS
# --------------------------------------------------

def normalize_prompt(prompt):

    prompt = prompt.strip().lower()
    prompt = re.sub(r"[.!?,]", "", prompt)

    return " ".join(prompt.split())


def is_confirmation(prompt):

    return normalize_prompt(prompt) in CONFIRMATION_WORDS


def is_cancellation(prompt):

    return normalize_prompt(prompt) in CANCELLATION_WORDS


def clear_assistant_state(assistant_state):

    assistant_state.clear()


def get_tool_data(result):

    """
    Extract structured data returned by FastMCP.
    """

    data = getattr(result, "data", None)

    if isinstance(data, dict):
        return data

    if isinstance(data, str):

        try:
            return json.loads(data)
        except json.JSONDecodeError:
            pass

    return {
        "success": False,
        "message": "Unable to interpret the tool response."
    }


def format_amount(amount):

    return f"₹{float(amount):,.2f}"


# --------------------------------------------------
# PAYMENT CONFIRMATION HANDLER
# --------------------------------------------------

async def handle_payment_state(
    client,
    prompt,
    authenticated_user_id,
    assistant_state
):

    """
    Handle confirmation, OTP and final confirmation.

    These operations are controlled by Python.
    Qwen cannot independently invoke confirmation tools.
    """

    stage = assistant_state.get("stage")
    transaction_id = assistant_state.get("transaction_id")

    # Ensure this state belongs to the authenticated user.
    if assistant_state.get("user_id") != authenticated_user_id:

        clear_assistant_state(assistant_state)

        return (
            "Your previous payment session is no longer available. "
            "Please start again."
        )

    # --------------------------------------------------
    # CANCELLATION
    # --------------------------------------------------

    if is_cancellation(prompt):

        clear_assistant_state(assistant_state)

        return (
            "I will not proceed with this payment. "
            "No payment was executed by this assistant flow. "
            "The pending transaction record remains in the database."
        )

    # --------------------------------------------------
    # FIRST CONFIRMATION
    # --------------------------------------------------

    if stage == "awaiting_first_confirmation":

        if not is_confirmation(prompt):

            return (
                "Your payment is still awaiting confirmation.\n\n"
                f"Recipient: {assistant_state['receiver']}\n"
                f"Amount: {format_amount(assistant_state['amount'])}\n\n"
                "Reply CONFIRM to proceed or CANCEL to stop."
            )

        result = await client.call_tool(
            "confirm_payment",
            {
                "transaction_id": transaction_id,
                "user_id": authenticated_user_id
            }
        )

        data = get_tool_data(result)

        if not data.get("success"):

            if data.get("status") == "confirmed":

                assistant_state["stage"] = "retry_available"

                return (
                    "Your payment was confirmed, but execution failed. "
                    "Reply RETRY if you want to try execution again."
                )

            return data.get(
                "message",
                "Payment confirmation failed."
            )

        status = data.get("status")

        # Mid-tier payment completed.
        
        if data.get("success") and data.get("status") == "completed":

            # Preserve transaction details before clearing state.
            receiver = assistant_state.get("receiver", "Unknown")
            amount = assistant_state.get("amount", 0)

            clear_assistant_state(assistant_state)

            return (
                "Final confirmation received. "
                "Payment completed successfully.\n\n"
                f"Recipient: {receiver}\n"
                f"Amount: {format_amount(amount)}\n"
                f"Transaction ID: {transaction_id}"
            )


        # High-tier payment requires OTP.
        if status == "awaiting_otp":

            assistant_state["stage"] = "awaiting_otp"

            return (
                "Your first confirmation was received.\n\n"
                f"Recipient: {data.get('receiver', assistant_state['receiver'])}\n"
                f"Amount: {format_amount(data.get('amount', assistant_state['amount']))}\n\n"
                "An OTP has been generated. "
                "Enter the six-digit OTP to continue."
            )

        return (
            "The payment has not completed. "
            "Please check the transaction status."
        )

    # --------------------------------------------------
    # OTP VERIFICATION
    # --------------------------------------------------

    if stage == "awaiting_otp":

        entered_otp = prompt.strip()

        if not entered_otp.isdigit() or len(entered_otp) != 6:

            return (
                "Please enter the six-digit OTP. "
                "You can also reply CANCEL to stop this assistant flow."
            )

        result = await client.call_tool(
            "verify_payment_otp",
            {
                "transaction_id": transaction_id,
                "entered_otp": entered_otp,
                "user_id": authenticated_user_id
            }
        )

        data = get_tool_data(result)

        if not data.get("success"):

            status = data.get("status")

            if status in {"otp_expired", "otp_locked"}:

                clear_assistant_state(assistant_state)

            return data.get(
                "message",
                "OTP verification failed."
            )

        if data.get("status") == "otp_verified":

            assistant_state["stage"] = "awaiting_final_confirmation"

            return (
                "OTP verified successfully.\n\n"
                f"Recipient: {data.get('receiver', assistant_state['receiver'])}\n"
                f"Amount: {format_amount(data.get('amount', assistant_state['amount']))}\n\n"
                "Please review these details. "
                "Reply CONFIRM to complete the payment or CANCEL to stop."
            )

        return "OTP verification did not complete successfully."

    # --------------------------------------------------
    # FINAL CONFIRMATION
    # --------------------------------------------------

    if stage == "awaiting_final_confirmation":

        if not is_confirmation(prompt):

            return (
                "OTP verification is complete, but your payment "
                "still requires final confirmation.\n\n"
                f"Recipient: {assistant_state['receiver']}\n"
                f"Amount: {format_amount(assistant_state['amount'])}\n\n"
                "Reply CONFIRM to complete the payment or CANCEL to stop."
            )

        result = await client.call_tool(
            "final_confirm_payment",
            {
                "transaction_id": transaction_id,
                "user_id": authenticated_user_id
            }
        )

        data = get_tool_data(result)

        if data.get("success") and data.get("status") == "completed":

            clear_assistant_state(assistant_state)

            return (
                "Final confirmation received. "
                "Payment completed successfully.\n\n"
                f"Recipient: {assistant_state.get('receiver', 'Unknown')}\n"
                f"Amount: {format_amount(assistant_state.get('amount', 0))}\n"
                f"Transaction ID: {transaction_id}"
            )

        return data.get(
            "message",
            "Payment execution failed. No successful completion was reported."
        )

    # --------------------------------------------------
    # RETRY CONFIRMED MID-TIER PAYMENT
    # --------------------------------------------------

    if stage == "retry_available":

        if normalize_prompt(prompt) != "retry":

            return (
                "The payment was confirmed, but execution failed. "
                "Reply RETRY to try again or CANCEL to stop this assistant flow."
            )

        result = await client.call_tool(
            "execute_payment",
            {
                "transaction_id": transaction_id,
                "user_id": authenticated_user_id
            }
        )

        data = get_tool_data(result)

        if data.get("success") and data.get("status") == "completed":

            clear_assistant_state(assistant_state)

            return (
                "Payment completed successfully after retry.\n\n"
                f"Recipient: {assistant_state.get('receiver', 'Unknown')}\n"
                f"Amount: {format_amount(assistant_state.get('amount', 0))}"
            )

        return data.get(
            "message",
            "Payment retry failed."
        )

    clear_assistant_state(assistant_state)

    return "The payment session is invalid. Please start again."


# --------------------------------------------------
# MAIN MESSAGE PROCESSOR
# --------------------------------------------------

async def process_message(
    prompt,
    authenticated_user_id,
    assistant_state=None
):

    """
    Process a user's message.

    assistant_state is maintained by the Flask session.
    """

    if assistant_state is None:
        assistant_state = {}

    project_root = Path(__file__).resolve().parent.parent

    transport = StdioTransport(
        command=sys.executable,
        args=["-m", "mcp_server.server"],
        cwd=str(project_root)
    )

    async with Client(transport) as client:

        # Discover MCP tools.
        mcp_tools = await client.list_tools()

        # If a payment is already in progress,
        # handle it without asking the LLM to decide.
        if assistant_state.get("stage"):

            return await handle_payment_state(
                client,
                prompt,
                authenticated_user_id,
                assistant_state
            )

        # Only expose safe tools to Qwen.
        ollama_tools = convert_mcp_tools_to_ollama(mcp_tools)

        messages = [
            {
                "role": "system",
                "content": (
                    "You are GPay Assistant, a banking assistant. "

                    "The user is already authenticated. "

                    "When the user asks about their account balance, "
                    "call check_balance. "

                    "When the user asks about transaction history, "
                    "call get_transaction_history. "

                    "When the user explicitly requests a payment, "
                    "call create_payment with the recipient and amount. "

                    "Never ask for the user's ID. "

                    "Never invent account information, balances, "
                    "transaction details or payment results. "

                    "Never claim a payment was completed unless "
                    "the tool reports status completed. "

                    "Never claim that a payment is confirmed merely "
                    "because the user requested it. "

                    "Keep responses concise."
                )
            },
            {
                "role": "user",
                "content": prompt
            }
        ]

        # Ask Qwen to process the request.
        response = generate_response(
            messages=messages,
            tools=ollama_tools
        )

        tool_calls = getattr(response.message, "tool_calls", None)

        # --------------------------------------------------
        # NO TOOL REQUESTED
        # --------------------------------------------------

        if not tool_calls:

            return response.message.content or (
                "I couldn't process that request."
            )

        # Process only one tool call per user message.

        # Process only one tool call per user message.
        if len(tool_calls) != 1:
            return "I can process only one operation at a time. Please try again."

        tool_call = tool_calls[0]

        tool_name = tool_call.function.name
        arguments = tool_call.function.arguments or {}

        # Validate the requested tool.
        if tool_name not in ALLOWED_LLM_TOOLS:
            return "Sorry, I cannot perform that operation."

        # Groq tool calls must have an ID.
        if not tool_call.id:
            return "I couldn't process the requested operation."

        # Parse tool arguments.
        if isinstance(arguments, str):
            try:
                arguments = json.loads(arguments)
            except json.JSONDecodeError:
                return "I couldn't understand the requested operation."

        if not isinstance(arguments, dict):
            return "The requested operation contains invalid parameters."

        # --------------------------------------------------
        # BALANCE AND HISTORY
        # --------------------------------------------------

        if tool_name in READ_TOOLS:

            # Always use the authenticated user's ID.
            arguments.pop("user_id", None)
            arguments["user_id"] = authenticated_user_id

            result = await client.call_tool(
                tool_name,
                arguments
            )

            data = get_tool_data(result)

            # Send Groq the assistant's original tool-call message.
            messages.append({
                "role": "assistant",
                "content": response.message.content,
                "tool_calls": [
                    {
                        "id": tool_call.id,
                        "type": "function",
                        "function": {
                            "name": tool_name,
                            "arguments": json.dumps(arguments)
                        }
                    }
                ]
            })

            # Return the MCP result using Groq's expected tool_call_id.
            messages.append({
                "role": "tool",
                "tool_call_id": tool_call.id,
                "content": json.dumps(data, default=str)
            })

            # Ask Groq to generate a natural-language response.
            final_response = generate_response(messages)

            return final_response.message.content or (
                "I couldn't generate a response."
            )

        # --------------------------------------------------
        # CREATE PAYMENT
        # --------------------------------------------------

        if tool_name == "create_payment":

            # Never accept user_id from Qwen.
            arguments.pop("user_id", None)

            arguments["user_id"] = authenticated_user_id

            result = await client.call_tool(
                "create_payment",
                arguments
            )

            data = get_tool_data(result)

            if not data.get("success"):

                return data.get(
                    "message",
                    "The payment could not be initiated."
                )

            status = data.get("status")

            # Small payments execute directly.
            if status == "completed":

                return (
                    "Payment completed successfully.\n\n"
                    f"Recipient: {data.get('receiver', 'Unknown')}\n"
                    f"Amount: {format_amount(data.get('amount', 0))}\n"
                    f"Transaction ID: {data.get('transaction_id', '')}"
                )

            # Medium and high-value payments require confirmation.
            if status == "awaiting_first_confirmation":

                assistant_state.update({
                    "stage": "awaiting_first_confirmation",
                    "transaction_id": data["transaction_id"],
                    "receiver": data["receiver"],
                    "amount": float(data["amount"]),
                    "user_id": authenticated_user_id
                })

                return (
                    "Please review your payment details.\n\n"
                    f"Recipient: {data['receiver']}\n"
                    f"Amount: {format_amount(data['amount'])}\n\n"
                    "Reply CONFIRM to proceed or CANCEL to stop."
                )

            return (
                "The payment request was received, "
                "but its status needs to be checked."
            )

        # --------------------------------------------------
        # REJECT UNAUTHORIZED TOOL REQUESTS
        # --------------------------------------------------

        return (
            "Sorry, I cannot perform that operation."
        )


# --------------------------------------------------
# LOCAL TEST
# --------------------------------------------------

if __name__ == "__main__":

    answer = asyncio.run(
        process_message(
            "Send ₹500 to USER_B",
            "USER_A",
            {}
        )
    )

    print("\nAssistant:", answer)
