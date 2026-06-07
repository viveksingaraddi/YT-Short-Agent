from typing import TypedDict, Optional, List

class GraphState(TypedDict):
    """
    Represents the state of our LangGraph workflow.
    """
    project_id: int
    topic: str
    video_type: str # 'Shorts' or 'Long'
    script: Optional[str]
    voice_path: Optional[str]
    visuals_dir: Optional[str]
    subtitle_path: Optional[str]
    final_video_path: Optional[str]
    thumbnail_path: Optional[str]
    youtube_url: Optional[str]
    status: str
    errors: List[str]
