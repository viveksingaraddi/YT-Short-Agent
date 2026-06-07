import sys
import logging
from agents.gemini_integration_agent import GeminiIntegrationAgent

logging.basicConfig(level=logging.INFO)

def test_gemini_agent():
    print("--- Testing GeminiIntegrationAgent ---")
    agent = GeminiIntegrationAgent()
    topic = "The hidden secrets of the pyramids"
    
    plan = agent.generate_creative_direction(topic)
    
    print("\n--- OUTPUT PLAN ---")
    print(f"Hook: {plan.get('hook_text')}")
    print(f"Scenes count: {len(plan.get('scenes', []))}")
    print(f"BGM Style: {plan.get('audio_experience', {}).get('background_music_style')}")
    print(f"Retention Score: {plan.get('retention_analysis', {}).get('overall_score')}")
    
    if len(plan.get('scenes', [])) >= 10:
        print("\n✅ SUCCESS: Agent generated a valid scene plan.")
    else:
        print("\n❌ FAILURE: Agent generated too few scenes.")

if __name__ == '__main__':
    test_gemini_agent()
