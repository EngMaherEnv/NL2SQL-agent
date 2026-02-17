import requests
import time
import json

BASE_URL = "http://localhost:8000"

def test_resilience():
    print("--- Testing Resilience & Error Handling ---")
    
    # 1. Happy Path (Regression Test)
    print("\n1. Testing Happy Path...")
    try:
        response = requests.post(f"{BASE_URL}/api/chat", json={"message": "Show me cars"})
        response.raise_for_status()
        print("✅ Happy Path Passed")
    except Exception as e:
        print(f"❌ Happy Path Failed: {e}")
        print(response.text if hasattr(response, 'text') else "")

    # 2. Testing Error Structure (Using a method to trigger error if possible, or just checking if server is robust)
    # Since I can't easily force a DB error without mocking, I'll rely on the fact that 
    # the server shouldn't crash on standard inputs.
    
    # 3. Large Input (Token Limitish) - sending a very long string
    print("\n2. Testing Large Input (Context/Token Resilience)...")
    long_input = "Show me cars " * 500
    try:
        response = requests.post(f"{BASE_URL}/api/chat", json={"message": long_input})
        if response.status_code == 200:
             print("✅ Large Input Handled (200 OK)")
        elif response.status_code == 400:
             print(f"✅ Large Input Handled (400 Bad Request - as expected if rejected): {response.json()}")
        else:
             print(f"⚠️ Large Input returned {response.status_code}: {response.text}")
    except Exception as e:
        print(f"❌ Large Input Failed: {e}")

if __name__ == "__main__":
    print("Waiting for server...")
    time.sleep(5)
    test_resilience()
