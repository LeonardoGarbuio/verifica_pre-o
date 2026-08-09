"""Monitora Air Force 1 masculinos da Nike e envia alertas pelo Telegram."""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup
from dotenv import load_dotenv


BASE_DIR = Path(__file__).resolve().parent
STATE_FILE = BASE_DIR / "estado.json"
load_dotenv(BASE_DIR / ".env")

NIKE_CATEGORY_URL = os.getenv(
    "NIKE_CATEGORY_URL",
    "https://www.nike.com.br/nav/categorias/tenis/genero/masculino/modelos/airforce1",
)
TARGET_PRICE = float(os.getenv("TARGET_PRICE", "750"))
CHECK_INTERVAL_HOURS = float(os.getenv("CHECK_INTERVAL_HOURS", "6"))
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "")
BROWSER_HEADLESS = os.getenv("BROWSER_HEADLESS", "false").lower() == "true"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 Chrome/131.0 Safari/537.36"
    ),
    "Accept-Language": "pt-BR,pt;q=0.9,en;q=0.8",
}


def parse_brazilian_price(value: str) -> float | None:
    match = re.search(r"R\$\s*([\d.]+,\d{2})", value)
    if not match:
        return None
    return float(match.group(1).replace(".", "").replace(",", "."))


def format_brl(value: float) -> str:
    return f"R$ {value:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def validate_nike_url(url: str) -> None:
    hostname = (urlparse(url).hostname or "").lower()
    if hostname != "nike.com.br" and not hostname.endswith(".nike.com.br"):
        raise ValueError("Por seguranca, o monitor aceita somente URLs do dominio nike.com.br.")


def get_category_html() -> str:
    validate_nike_url(NIKE_CATEGORY_URL)
    try:
        response = requests.get(NIKE_CATEGORY_URL, headers=HEADERS, timeout=30)
        response.raise_for_status()
        return response.text
    except requests.RequestException as exc:
        is_forbidden = isinstance(exc, requests.HTTPError) and (
            exc.response is not None and exc.response.status_code == 403
        )
        is_certificate_error = isinstance(exc, requests.exceptions.SSLError)
        if not is_forbidden and not is_certificate_error:
            raise
        logging.warning(
            "A requisicao direta nao funcionou (%s); tentando com navegador...",
            type(exc).__name__,
        )
        return get_page_with_browser(NIKE_CATEGORY_URL)


def get_products() -> list[dict]:
    soup = BeautifulSoup(get_category_html(), "html.parser")
    products = {}

    for anchor in soup.find_all("a", href=True):
        name = re.sub(r"\s+", " ", anchor.get_text(" ", strip=True))
        lower_name = name.lower()
        if "air force" not in lower_name:
            continue
        if any(term in lower_name for term in ("feminino", "infantil", "pré-adolescente", "juvenil")):
            continue

        url = urljoin(NIKE_CATEGORY_URL, anchor["href"])
        try:
            validate_nike_url(url)
        except ValueError:
            continue

        card = anchor
        price = None
        for _ in range(6):
            card_text = re.sub(r"\s+", " ", card.get_text(" ", strip=True))
            pix_match = re.search(r"R\$\s*[\d.]+,\d{2}\s+no\s+Pix", card_text, re.I)
            if pix_match:
                price = parse_brazilian_price(pix_match.group(0))
                break
            if card.parent is None:
                break
            card = card.parent

        if price is not None and url not in products:
            products[url] = {"name": name, "url": url, "price": price}

    if not products:
        raise ValueError(
            "Nenhum Air Force 1 masculino foi encontrado na pagina da Nike. "
            "A pagina pode estar bloqueando o navegador ou ter mudado de estrutura."
        )
    return list(products.values())


def get_page_with_browser(url: str) -> str:
    validate_nike_url(url)
    try:
        from selenium import webdriver
        from selenium.webdriver.chrome.options import Options
    except ImportError as exc:
        raise RuntimeError(
            "Instale o Selenium com 'python -m pip install selenium --no-deps'."
        ) from exc

    options = Options()
    if BROWSER_HEADLESS:
        options.add_argument("--headless=new")
    options.add_argument("--window-size=1920,1080")
    options.add_argument(f"--user-agent={HEADERS['User-Agent']}")
    options.add_argument("--disable-blink-features=AutomationControlled")
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")
    options.add_argument("--disable-gpu")

    driver = webdriver.Chrome(options=options)
    try:
        driver.set_page_load_timeout(60)
        driver.get(url)
        time.sleep(4)
        html = driver.page_source
        if "Access Denied" in html or "Reference #" in html:
            raise RuntimeError(
                "A Nike tambem bloqueou o navegador automatizado. "
                "Verifique se o Chrome esta atualizado."
            )
        return html
    finally:
        driver.quit()


def has_target_size(product_url: str) -> bool:
    """Retorna True se o produto tiver o tamanho 41 ou 42 disponivel."""
    html = get_page_with_browser(product_url)
    soup = BeautifulSoup(html, "html.parser")
    target_sizes = {"41", "42"}

    for element in soup.find_all(["button", "input", "label", "li"]):
        value = element.get("value", "")
        text = re.sub(r"\s+", " ", element.get_text(" ", strip=True))
        aria_label = element.get("aria-label", "")
        candidates = {str(value).strip(), text.strip(), str(aria_label).strip()}
        if not candidates.intersection(target_sizes):
            continue

        attributes = " ".join(
            [
                str(element.get("class", "")),
                str(element.get("aria-disabled", "")),
                str(element.get("data-disabled", "")),
                str(element.get("data-available", "")),
            ]
        ).lower()
        if element.has_attr("disabled"):
            continue
        if any(term in attributes for term in ("disabled", "unavailable", "soldout", "out-of-stock")):
            continue
        return True

    return False


def send_telegram(message: str) -> None:
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        raise RuntimeError("Configure TELEGRAM_BOT_TOKEN e TELEGRAM_CHAT_ID no .env.")
    endpoint = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    response = requests.post(
        endpoint,
        data={"chat_id": TELEGRAM_CHAT_ID, "text": message},
        timeout=30,
    )
    response.raise_for_status()


def load_state() -> dict:
    if not STATE_FILE.exists():
        return {"qualifying": {}}
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {"qualifying": {}}


def save_state(state: dict) -> None:
    STATE_FILE.write_text(
        json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def check_once() -> None:
    products = get_products()
    state = load_state()
    previous_qualifying = state.get("qualifying", {})
    if not isinstance(previous_qualifying, dict):
        previous_qualifying = {}
    current_qualifying = {}

    logging.info("Encontrados %d Air Force 1 masculino(s).", len(products))
    for product in products:
        price = product["price"]
        qualifies = price <= TARGET_PRICE
        size_available = False
        if qualifies:
            try:
                size_available = has_target_size(product["url"])
            except Exception as exc:
                logging.warning("Nao foi possivel verificar tamanhos de %s: %s", product["name"], exc)
            qualifies = size_available

        logging.info(
            "%s | %s | tamanho 41/42: %s",
            product["name"],
            format_brl(price),
            "disponivel" if size_available else "indisponivel",
        )
        if qualifies:
            current_qualifying[product["url"]] = price

        if qualifies and product["url"] not in previous_qualifying:
            message = (
                "Alerta: Air Force 1 atingiu seu alvo!\n\n"
                f"{product['name']}\n"
                f"Preco: {format_brl(price)}\n"
                "Tamanho 41 ou 42 disponivel\n"
                f"Alvo: {format_brl(TARGET_PRICE)}\n\n"
                f"{product['url']}"
            )
            send_telegram(message)
            logging.info("Alerta enviado para %s.", product["name"])

    state.update(
        {
            "qualifying": current_qualifying,
            "last_checked_at": datetime.now(timezone.utc).isoformat(),
        }
    )
    save_state(state)


def main() -> None:
    parser = argparse.ArgumentParser(description="Monitora Air Force 1 masculino da Nike.")
    parser.add_argument(
        "--once",
        action="store_true",
        help="faz uma unica consulta e encerra (usado pelo GitHub Actions)",
    )
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(message)s",
        datefmt="%d/%m/%Y %H:%M:%S",
    )
    interval_seconds = CHECK_INTERVAL_HOURS * 60 * 60
    logging.info("Monitor iniciado. Verificacao a cada %.1f hora(s).", CHECK_INTERVAL_HOURS)

    if args.once:
        check_once()
        return

    while True:
        try:
            check_once()
        except Exception as exc:
            logging.exception("Falha na verificacao: %s", exc)
        time.sleep(interval_seconds)


if __name__ == "__main__":
    main()
