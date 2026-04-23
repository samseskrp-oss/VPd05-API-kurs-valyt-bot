# Travel Wallet Telegram Bot

Telegram-бот на `pytelegrambotapi` для учёта расходов в поездке с конвертацией валют через:

- `http://api.exchangerate.host/convert`

## Что умеет

- Создавать несколько путешествий на пользователя
- Выбирать активное путешествие
- Хранить курс, баланс и историю расходов
- Принимать любое число как расход в валюте страны пребывания
- Показывать расход в домашней валюте и подтверждать его через inline-кнопки
- Управлять через inline-меню и команды:
  - `/newtrip`
  - `/switch`
  - `/balance`
  - `/history`
  - `/setrate`

## Настройка

1. Создайте `.env`:

```env
ACCESS_KEY=your_exchangerate_host_key
TELEGRAM_BOT_TOKEN=your_telegram_bot_token
```

2. Создайте и активируйте виртуальное окружение:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

Если `python` не в `PATH`, можно использовать полный путь, например:

```powershell
& "C:\Program Files\PostgreSQL\18\pgAdmin 4\python\python.exe" -m virtualenv .venv
.\.venv\Scripts\Activate.ps1
```

3. Установите зависимости:

```powershell
pip install -r requirements.txt
```

4. Запустите:

```powershell
python bot.py
```
