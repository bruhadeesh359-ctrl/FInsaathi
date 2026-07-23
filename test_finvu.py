import requests
import json

url = "https://finsense.finvu.in/ConnectHub/FIU/API/V1/User/Login"
payload = {
    "header": {
        "channelId": "finsense",
        "ts": "2020-01-13T12:58:33.501+0000",
        "rid": "f871126b-dd3f-4bb4-be8c-b1911b57a893"
    },
    "body": {
        "userId": "pfm@dhanaprayoga",
        "password": "7777"
    }
}
headers = {"Content-Type": "application/json"}

try:
    print(f"Testing URL: {url}")
    res = requests.post(url, json=payload, headers=headers)
    print("Status Code:", res.status_code)
    print("Response:", res.text)
except Exception as e:
    print("Exception:", str(e))
