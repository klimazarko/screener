"""check_env.py: проверка доступа к песочнице (занятие 1, слайд 55).

Установка библиотек и SDK брокера описана в README.md.
"""
import os
from dotenv import load_dotenv
from sdk import Client, INVEST_GRPC_API_SANDBOX

load_dotenv()                     # читает TOKEN из файла .env
TOKEN = os.environ["TOKEN"]

with Client(TOKEN, target=INVEST_GRPC_API_SANDBOX) as client:
    accounts = client.users.get_accounts().accounts
    print("Sandbox OK, счетов:", len(accounts))
    if not accounts:              # счёт в песочнице ещё не открыт
        opened = client.sandbox.open_sandbox_account()
        print("Открыт счёт песочницы:", opened.account_id)
    for a in client.users.get_accounts().accounts:
        print("ACCOUNT_ID для файла .env:", a.id)
