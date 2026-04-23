import requests


class ExchangeAPIError(Exception):
    pass


class ExchangeRateClient:
    BASE_URL = "http://api.exchangerate.host/convert"

    def __init__(self, access_key: str, timeout: int = 15) -> None:
        self.access_key = access_key
        self.timeout = timeout

    def _request_convert(self, from_currency: str, to_currency: str, amount: float) -> dict:
        params = {
            "access_key": self.access_key,
            "from": from_currency.upper(),
            "to": to_currency.upper(),
            "amount": amount,
        }
        try:
            response = requests.get(self.BASE_URL, params=params, timeout=self.timeout)
            response.raise_for_status()
            payload = response.json()
        except requests.RequestException as exc:
            raise ExchangeAPIError("Ошибка сети при обращении к API курса валют.") from exc
        except ValueError as exc:
            raise ExchangeAPIError("API вернул некорректный JSON.") from exc

        if not payload.get("success"):
            details = payload.get("error", {}).get("info") or "Неизвестная ошибка API."
            raise ExchangeAPIError(f"API вернул ошибку: {details}")

        result = payload.get("result")
        if result is None:
            raise ExchangeAPIError("API не вернул поле result.")

        return payload

    def get_rate(self, from_currency: str, to_currency: str) -> float:
        payload = self._request_convert(from_currency, to_currency, 1.0)
        query = payload.get("query", {})
        from_amount = query.get("amount", 1.0)
        result = float(payload["result"])
        if from_amount == 0:
            raise ExchangeAPIError("API вернул нулевую сумму в query.amount.")
        return result / float(from_amount)

    def convert(self, from_currency: str, to_currency: str, amount: float) -> float:
        payload = self._request_convert(from_currency, to_currency, amount)
        return float(payload["result"])
