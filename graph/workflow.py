from langgraph.graph import StateGraph, END
from graph.state import GraphState
from core.logger import setup_logger

logger = setup_logger("workflow")

# Dummy Agent Functions for Phase 1 (To be implemented in future phases)
def trend_agent(state: GraphState) -> GraphState:
    logger.info("Executing trend_agent...")
    return state

def script_agent(state: GraphState) -> GraphState:
    logger.info("Executing script_agent...")
    return state

def voice_agent(state: GraphState) -> GraphState:
    logger.info("Executing voice_agent...")
    return state

def image_agent(state: GraphState) -> GraphState:
    logger.info("Executing image_agent...")
    return state

def subtitle_agent(state: GraphState) -> GraphState:
    logger.info("Executing subtitle_agent...")
    return state

def video_agent(state: GraphState) -> GraphState:
    logger.info("Executing video_agent...")
    return state

def thumbnail_agent(state: GraphState) -> GraphState:
    logger.info("Executing thumbnail_agent...")
    return state

def upload_agent(state: GraphState) -> GraphState:
    logger.info("Executing upload_agent...")
    return state

def build_graph():
    """Compiles the LangGraph workflow."""
    workflow = StateGraph(GraphState)
    
    # Add Nodes
    workflow.add_node("trend", trend_agent)
    workflow.add_node("script", script_agent)
    workflow.add_node("voice", voice_agent)
    workflow.add_node("image", image_agent)
    workflow.add_node("subtitle", subtitle_agent)
    workflow.add_node("video", video_agent)
    workflow.add_node("thumbnail", thumbnail_agent)
    workflow.add_node("upload", upload_agent)
    
    # Define Edges
    workflow.set_entry_point("trend")
    workflow.add_edge("trend", "script")
    workflow.add_edge("script", "voice")
    workflow.add_edge("voice", "image")
    workflow.add_edge("image", "subtitle")
    workflow.add_edge("subtitle", "video")
    workflow.add_edge("video", "thumbnail")
    workflow.add_edge("thumbnail", "upload")
    workflow.add_edge("upload", END)
    
    # Compile
    return workflow.compile()

app = build_graph()
