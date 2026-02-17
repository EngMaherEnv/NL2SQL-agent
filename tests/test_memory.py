import requests
import json
import time

BASE_URL = "http://localhost:8000"

def test_memory():
    print("--- Testing Session Memory ---")
    
    # 1. Start a session
    session_id = f"test-mem-{int(time.time())}"
    print(f"Session ID: {session_id}")
    
    # 2. Ask First Question
    q1 = "Show me all SUVs."
    print(f"\nUser: {q1}")
    data1 = requests.post(f"{BASE_URL}/api/chat", json={"message": q1, "session_id": session_id}).json()
    print(f"Agent: {data1.get('markdown_answer')}")
    
    # 3. Ask Follow-up (Contextual)
    q2 = "Which of those are available?"
    print(f"\nUser: {q2}")
    data2 = requests.post(f"{BASE_URL}/api/chat", json={"message": q2, "session_id": session_id}).json()
    print(f"Agent: {data2.get('markdown_answer')}")
    
    return data2

if __name__ == "__main__":
    time.sleep(5)
    test_memory()
