#!/bin/bash

# --- CONFIGURAZIONE (Modifica se necessario) ---
SERVICE_NAME="megachat"
PROJECT_DIR="/home/megachat"   # Cartella dove sta il main.py
VENV_DIR="$PROJECT_DIR/megachat_env"      # Cartella del Virtual Environment
PYTHON_EXEC="$VENV_DIR/bin/python"        # Eseguibile Python
PIP_EXEC="$VENV_DIR/bin/pip"             # pip del venv
MAIN_SCRIPT="main.py"                     # Nome del file principale
BOT_USER="ubuntu"                         # Utente Linux che eseguirà il bot
ENV_FILE="$PROJECT_DIR/.env"             # File variabili d'ambiente
# -----------------------------------------------

GREEN='\033[0;32m'
RED='\033[0;31m'
YELLOW='\033[1;33m'
NC='\033[0m'

echo -e "${GREEN}--- MEGACHAT SERVICE INSTALLER ---${NC}"

# 1. Controllo privilegi di root
if [ "$EUID" -ne 0 ]; then
  echo -e "${RED}Errore: Devi eseguire questo script con sudo!${NC}"
  echo "Usa: sudo ./setup_service.sh"
  exit 1
fi

# 2. Verifica esistenza file
if [ ! -f "$PROJECT_DIR/$MAIN_SCRIPT" ]; then
  echo -e "${RED}Errore: Non trovo $MAIN_SCRIPT in $PROJECT_DIR${NC}"
  exit 1
fi

# 3. Crea il virtual environment se non esiste
if [ ! -d "$VENV_DIR" ]; then
  echo "Creazione virtual environment in $VENV_DIR..."
  sudo -u "$BOT_USER" python3 -m venv "$VENV_DIR"
  if [ $? -ne 0 ]; then
    echo -e "${RED}Errore: impossibile creare il virtual environment.${NC}"
    echo "Installa python3-venv con: sudo apt install python3-venv"
    exit 1
  fi
  echo -e "${GREEN}Virtual environment creato.${NC}"
fi

# 4. Installa/aggiorna le dipendenze
echo "Installazione dipendenze da requirements.txt..."
sudo -u "$BOT_USER" "$PIP_EXEC" install --upgrade pip -q
sudo -u "$BOT_USER" "$PIP_EXEC" install -r "$PROJECT_DIR/requirements.txt"
if [ $? -ne 0 ]; then
  echo -e "${RED}Errore durante l'installazione delle dipendenze.${NC}"
  exit 1
fi
echo -e "${GREEN}Dipendenze installate.${NC}"

# 5. Verifica presenza file .env
if [ ! -f "$ENV_FILE" ]; then
  echo -e "${YELLOW}Attenzione: file .env non trovato in $PROJECT_DIR${NC}"
  echo "Copia .env.example in .env e compila le variabili prima di avviare il servizio:"
  echo "  cp $PROJECT_DIR/.env.example $PROJECT_DIR/.env"
  echo "  nano $PROJECT_DIR/.env"
fi

echo "Creazione del file di servizio in /etc/systemd/system/$SERVICE_NAME.service..."

# 6. Creazione del file .service
cat <<EOF > /etc/systemd/system/$SERVICE_NAME.service
[Unit]
Description=Megachat Telegram Bot Service
After=network.target mysql.service
Requires=mysql.service

[Service]
User=$BOT_USER
Group=$BOT_USER
WorkingDirectory=$PROJECT_DIR
ExecStart=$PYTHON_EXEC $MAIN_SCRIPT
Restart=always
RestartSec=10
Environment=PYTHONUNBUFFERED=1
EnvironmentFile=-$ENV_FILE

# Limiti di sicurezza
NoNewPrivileges=true
PrivateTmp=true

[Install]
WantedBy=multi-user.target
EOF

echo -e "${GREEN}File di servizio creato.${NC}"

# 7. Attivazione Systemd
echo "Ricaricamento demone Systemd..."
systemctl daemon-reload

echo "Abilitazione avvio automatico..."
systemctl enable $SERVICE_NAME

echo "Avvio del servizio..."
systemctl restart $SERVICE_NAME

# 8. Verifica Finale
sleep 2
echo -e "${GREEN}--- INSTALLAZIONE COMPLETATA ---${NC}"
echo "Stato attuale del servizio:"
echo "--------------------------------"
systemctl status $SERVICE_NAME --no-pager
echo "--------------------------------"
echo -e "Per vedere i log: ${GREEN}sudo journalctl -u $SERVICE_NAME -f${NC}"
echo -e "Per riavviare:    ${GREEN}sudo systemctl restart $SERVICE_NAME${NC}"
