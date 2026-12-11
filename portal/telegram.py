import httpx


def send_message(settings, client, destination, chat_id, body):
    if str(settings.destinations.get(destination)) != chat_id:
        return "disabled", None
    try:
        response = client.post(
            f"https://api.telegram.org/bot{settings.telegram_token}/sendMessage",
            json={"chat_id": int(chat_id), "text": body},
        )
        reply = response.json()
        if response.is_success and reply.get("ok") is True:
            result = reply["result"]
            message_id = result["message_id"]
            if str(result["chat"]["id"]) == chat_id and type(message_id) is int and message_id > 0:
                return "delivered", str(message_id)
        elif reply.get("ok") is False and 400 <= response.status_code < 500:
            return "rejected", None
    except (httpx.HTTPError, ValueError, TypeError, KeyError, AttributeError):
        pass
    return "uncertain", None
