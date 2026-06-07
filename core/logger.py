import logging
import sys
from core.config import config

def setup_logger(name: str) -> logging.Logger:
    """Sets up and returns a configured logger."""
    logger = logging.getLogger(name)
    
    if not logger.handlers:
        level = logging.getLevelName(config.LOG_LEVEL.upper())
        logger.setLevel(level)
        
        formatter = logging.Formatter(
            '%(asctime)s - %(name)s - %(levelname)s - %(message)s'
        )
        
        # Console handler
        ch = logging.StreamHandler(sys.stdout)
        ch.setFormatter(formatter)
        logger.addHandler(ch)
        
        # File handler (optional, but good for production)
        try:
            fh = logging.FileHandler("youtube_factory.log")
            fh.setFormatter(formatter)
            logger.addHandler(fh)
        except Exception:
            pass # Failsafe if file creation fails
            
    return logger
