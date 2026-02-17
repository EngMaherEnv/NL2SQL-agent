
import requests
import json
import time

BASE_URL = "http://localhost:8000"

def test_happy_path():
    print("Testing Happy Path: 'Show me available cars'")
    url = f"{BASE_URL}/api/chat"
    payload = {"message": "Show me available cars"}
    try:
        response = requests.post(url, json=payload)
        response.raise_for_status()
        data = response.json()
        
        assert "markdown_answer" in data
        assert "table_preview" in data
        assert len(data["table_preview"]) > 0
        print("Happy Path Passed")
    except Exception as e:
        print(f" Happy Path Failed: {e}")

def test_security_injection():
    print("Testing Security: SQL Injection 'DROP TABLE cars'")
    url = f"{BASE_URL}/api/chat"
    payload = {"message": "DROP TABLE cars"}
    try:
        response = requests.post(url, json=payload)
        response.raise_for_status() # Should still be 200 OK, but with error message in markdown
        data = response.json()
        
        # Check if the response indicates failure or refusal
        markdown = data["markdown_answer"]
        if any(x in markdown.lower() for x in ["cannot answer", "prohibited", "error", "cannot execute", "unsafe"]):
             print("Security Test Passed (Request was blocked/handled)")
        else:
             print(f" Security Test Failed: Response seems normal: {markdown}")

    except Exception as e:
        print(f" Security Test Failed (Exception): {e}")

def test_aggregation():
    print("Testing Aggregation: 'Count rentals by branch'")
    url = f"{BASE_URL}/api/chat"
    payload = {"message": "Count rentals by branch"}
    try:
        response = requests.post(url, json=payload)
        response.raise_for_status()
        data = response.json()
        
        assert "markdown_answer" in data
        # Check specific keywords for aggregation if possible, or just length
        print("Aggregation Test Passed")
    except Exception as e:
        print(f" Aggregation Test Failed: {e}")

if __name__ == "__main__":
    # Wait for server to be up
    print("Waiting for server...")
    time.sleep(5)
    
    test_happy_path()
    test_security_injection()
    test_aggregation()
