from sqlalchemy import Column, Integer, String, DateTime, ForeignKey
from sqlalchemy.orm import declarative_base, relationship
from datetime import datetime

Base = declarative_base()

class Project(Base):
    __tablename__ = 'projects'
    
    id = Column(Integer, primary_key=True, index=True)
    topic = Column(String, index=True)
    video_type = Column(String) # Shorts or Long
    script = Column(String, nullable=True)
    voice_path = Column(String, nullable=True)
    visuals_dir = Column(String, nullable=True)
    subtitle_path = Column(String, nullable=True)
    final_video_path = Column(String, nullable=True)
    thumbnail_path = Column(String, nullable=True)
    youtube_url = Column(String, nullable=True)
    status = Column(String, default="STARTED")
    created_at = Column(DateTime, default=datetime.utcnow)

    analytics = relationship("Analytics", back_populates="project")

class Analytics(Base):
    __tablename__ = 'analytics'
    
    id = Column(Integer, primary_key=True, index=True)
    project_id = Column(Integer, ForeignKey('projects.id'))
    views = Column(Integer, default=0)
    likes = Column(Integer, default=0)
    comments = Column(Integer, default=0)
    checked_at = Column(DateTime, default=datetime.utcnow)

    project = relationship("Project", back_populates="analytics")
