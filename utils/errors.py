class YouTubeFactoryError(Exception):
    """Base exception for all YouTube Factory errors."""
    pass

class DataFetchError(YouTubeFactoryError):
    """Raised when fetching data (like trends) fails."""
    pass

class GenerationError(YouTubeFactoryError):
    """Raised when content generation (text, audio, image, video) fails."""
    pass

class UploadError(YouTubeFactoryError):
    """Raised when YouTube upload fails."""
    pass
