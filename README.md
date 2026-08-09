# Monitor de precos Nike

Este programa consulta a pagina oficial da Nike com os Air Force 1 masculinos e envia uma mensagem no Telegram para cada modelo com preco menor ou igual a R$ 750,00 e tamanho 41 ou 42 disponivel.

## Configuracao local

1. Instale o Python 3.10 ou mais recente.
2. Abra o PowerShell nesta pasta e crie o ambiente virtual:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m pip install selenium==4.46.0 --no-deps websocket-client
```

3. Crie o arquivo `.env` copiando `.env.example`.
4. Preencha `TELEGRAM_BOT_TOKEN` e `TELEGRAM_CHAT_ID` no `.env`.

## Executar

```powershell
python monitor_preco.py
```

Para testar uma unica consulta:

```powershell
python monitor_preco.py --once
```

O programa consulta todos os Air Force 1 masculinos encontrados na categoria oficial da Nike. Quando um produto entra no alvo, ele envia um alerta individual e nao repete o alerta enquanto o produto continuar abaixo do preco definido.

## GitHub Actions

O arquivo `.github/workflows/monitor.yml` executa uma consulta a cada 6 horas, mesmo com o computador desligado. No repositorio do GitHub, cadastre estes secrets em **Settings > Secrets and variables > Actions**:

```text
TELEGRAM_BOT_TOKEN
TELEGRAM_CHAT_ID
```
