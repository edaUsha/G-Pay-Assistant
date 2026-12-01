from fastmcp import FastMCP

from mcp_server.tools import (
    check_balance,
    get_transaction_history,
    create_payment, confirm_payment, verify_payment_otp,final_confirm_payment,
    execute_payment
)

mcp = FastMCP("GPay Assistant")

mcp.tool()(check_balance)
mcp.tool()(get_transaction_history)
mcp.tool()(create_payment)
mcp.tool()(confirm_payment)
mcp.tool()(verify_payment_otp)
mcp.tool()(final_confirm_payment)
mcp.tool()(execute_payment)

if __name__ == "__main__":
    mcp.run()