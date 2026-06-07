import time
from functools import wraps
from core.logger import setup_logger

logger = setup_logger("retry_utils")

def retry_with_backoff(retries: int = 3, backoff_in_seconds: int = 1, exceptions=(Exception,)):
    """
    Retry decorator with exponential backoff.
    
    Args:
        retries: Maximum number of retries.
        backoff_in_seconds: Base backoff time in seconds.
        exceptions: Tuple of exceptions to catch and retry upon.
    """
    def decorator(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            x = 0
            while True:
                try:
                    return func(*args, **kwargs)
                except exceptions as e:
                    if x == retries:
                        logger.error(f"Function {func.__name__} failed after {retries} retries. Error: {e}")
                        raise
                    sleep_time = (backoff_in_seconds * 2 ** x)
                    logger.warning(f"Retrying {func.__name__} in {sleep_time} seconds due to: {e}")
                    time.sleep(sleep_time)
                    x += 1
        return wrapper
    return decorator
