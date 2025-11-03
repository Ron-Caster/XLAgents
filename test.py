# use a small loader to read tool definitions from a spreadsheet
import os

from langchain_groq import ChatGroq
from langgraph.graph import StateGraph, START, END
from langchain_core.messages import HumanMessage
from typing import TypedDict, Annotated
from langgraph.graph.message import add_messages
from langgraph.prebuilt import ToolNode, tools_condition

from tools_loader import load_tools_from_sheet

# Ask for API key at startup (if provided, set common env vars so SDKs pick it up).
api_key = input("Enter your GROQ API key: ").strip()
if api_key:
    # Set common names so various SDKs will find it. Overwrite to ensure runtime uses it.
    os.environ["GROQ_API_KEY"] = api_key
    
model = ChatGroq(model="llama-3.3-70b-versatile", temperature=0)

# Define the state
class State(TypedDict):
    messages: Annotated[list, add_messages]


# Load tools from a spreadsheet (`tools.csv` or `tools.xlsx`).
# Non-technical users can edit that spreadsheet in Excel.
tool_list = load_tools_from_sheet("tools.csv")

# Bind tools with LLM
llm_with_tools = model.bind_tools(tool_list)


# Define the nodes
def tool_calling_llm(state: State):
    return {"messages": [llm_with_tools.invoke(state["messages"]) ]}


def check_for_fallback(state: State):
    """Check if we need to invoke the fallback response."""
    last_message = state["messages"][-1]
    
    # If the last message has no tool calls, we need the fallback
    if hasattr(last_message, 'tool_calls') and not last_message.tool_calls:
        # Find the fallback tool from our loaded tools
        fallback_tool = None
        for tool in tool_list:
            if 'fallback' in tool.__name__.lower():
                fallback_tool = tool
                break
        
        if fallback_tool:
            # Call the fallback with empty input to get the response
            fallback_response = fallback_tool("")
            from langchain_core.messages import AIMessage
            return {"messages": [AIMessage(content=fallback_response)]}
    
    return {"messages": []}


# Define the workflow
workflow = StateGraph(State)

workflow.add_node("llm_with_tools", tool_calling_llm)
workflow.add_node("tools", ToolNode(tool_list))
workflow.add_node("fallback", check_for_fallback)


def route_after_llm(state: State) -> str:
    """Route to tools if there are tool calls, otherwise to fallback."""
    last_message = state["messages"][-1]
    if hasattr(last_message, 'tool_calls') and last_message.tool_calls:
        return "tools"
    return "fallback"


workflow.add_edge(START, "llm_with_tools")
workflow.add_conditional_edges(
    "llm_with_tools",
    route_after_llm,
    {"tools": "tools", "fallback": "fallback"}
)
workflow.add_edge("tools", END)
workflow.add_edge("fallback", END)

app = workflow.compile()

# 💡 Print the graph [added by me manually]
print("\n" + "="*80)
print("WORKFLOW GRAPH STRUCTURE:")
print("="*80)
print(app.get_graph().draw_ascii())
print("="*80 + "\n")


if __name__ == "__main__":
    # Example usage: User asks to merge two videos
    user_input = input("Enter your request'): ")
    
    result = app.invoke({"messages": [HumanMessage(content=user_input)]})
    
    print("\n" + "="*80)
    print("CONVERSATION RESULT:")
    print("="*80)
    
    for m in result['messages']:
        if hasattr(m, 'pretty_print'):
            m.pretty_print()
        else:
            print(m)
    
    print("\n" + "="*80)
