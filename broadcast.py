import asyncio
import aiohttp
import aiomysql
import os
import time
import logging

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

# --- CONFIGURAZIONE ---
TOKEN = os.environ.get("BROADCAST_TOKEN") or os.environ.get("MEGACHAT_TOKEN", "")
if not TOKEN:
    raise RuntimeError("Set BROADCAST_TOKEN (or MEGACHAT_TOKEN) in environment or .env file")

# Credenziali Database (Vecchio DB)
DB_CONFIG = {
    'host': os.environ.get("BROADCAST_DB_HOST", "localhost"),
    'user': os.environ.get("BROADCAST_DB_USER", ""),
    'password': os.environ.get("BROADCAST_DB_PASSWORD", ""),
    'db': os.environ.get("BROADCAST_DB_NAME", ""),
    'autocommit': True
}

# Messaggi (Supporto Multilingua)
# Puoi usare HTML o Markdown nel testo
MESSAGGI = {
    "it": (
        "🚀 <b>È arrivata la Nuova Versione!</b>\n\n"
        "Abbiamo riscritto il bot da zero per offrirti nuove funzioni:\n"
        "✅ Livelli e XP\n"
        "✅ Modalità Flash (Foto a tempo)\n"
        "✅ Bacheca Spotlight @MegachatSpotlight > Iscriviti per essere notificato\n"
        "✅ Niente più attese infinite!\n\n"
        "👉 <b>Clicca qui per avviare il nuovo bot:</b> /start"
    ),
    "en": (
        "🚀 <b>New Version is Here!</b>\n\n"
        "We rewrote the bot from scratch to give you:\n"
        "✅ Levels & XP\n"
        "✅ Flash Mode (Self-destructing photos)\n"
        "✅ Spotlight Board @MegachatSpotlight > Subscribe to be notified\n"
        "✅ No more waiting!\n\n"
        "👉 <b>Click here to start:</b> /start"
    )
}

# --- STATISTICHE GLOBALI ---
stats = {
    "total": 0,
    "sent": 0,
    "errors": 0,
    "blocked": 0,    # Utenti che hanno bloccato il bot
    "deleted": 0,    # Utenti non trovati
    "start_time": 0
}

# Configurazione Log
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')

async def get_users():
    """Recupera tutti gli utenti dal database."""
    logging.info("Connessione al database in corso...")
    try:
        conn = await aiomysql.connect(**DB_CONFIG)
        async with conn.cursor() as cur:
            # Selezioniamo solo chat_id e lang per risparmiare memoria
            await cur.execute("SELECT chat_id, lang FROM utenti")
            users = await cur.fetchall()
        conn.close()
        logging.info(f"Caricati {len(users)} utenti dal database.")
        return users
    except Exception as e:
        logging.error(f"Errore Database: {e}")
        exit(1)

async def send_worker(session, user, semaphore):
    """Invia il messaggio a un singolo utente gestendo i limiti."""
    chat_id, lang = user
    # Fallback lingua: se non è 'it', usa 'en'
    text = MESSAGGI.get(lang, MESSAGGI["en"]) 
    
    url = f"https://api.telegram.org/bot{TOKEN}/sendMessage"
    payload = {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True
    }

    async with semaphore: # Rispetta il limite di concorrenza
        try:
            async with session.post(url, json=payload) as response:
                resp_data = await response.json()
                
                if response.status == 200:
                    stats["sent"] += 1
                elif response.status == 429:
                    # Too Many Requests: Telegram ci dice di rallentare
                    wait_time = resp_data.get("parameters", {}).get("retry_after", 1)
                    logging.warning(f"⚠️ Limit hit. Sleeping {wait_time}s...")
                    await asyncio.sleep(wait_time)
                    # Riprova ricorsivamente (opzionale, qui contiamo come errore per semplicità)
                    stats["errors"] += 1
                elif response.status == 403:
                    # Forbidden: Utente ha bloccato il bot
                    stats["blocked"] += 1
                    stats["errors"] += 1
                elif response.status == 400:
                    # Bad Request: Chat non trovata o id invalido
                    stats["deleted"] += 1
                    stats["errors"] += 1
                else:
                    logging.error(f"Errore {response.status} per {chat_id}: {resp_data}")
                    stats["errors"] += 1

        except Exception as e:
            logging.error(f"Eccezione per {chat_id}: {e}")
            stats["errors"] += 1

        # Aggiornamento visuale ogni 100 messaggi inviati
        total_processed = stats["sent"] + stats["errors"]
        if total_processed % 50 == 0:
            print(f"\rProgress: {total_processed}/{stats['total']} | Sent: {stats['sent']} | Errors: {stats['errors']}", end="")

async def main():
    stats["start_time"] = time.time()
    
    # 1. Recupera Utenti
    users = await get_users()
    stats["total"] = len(users)

    if stats["total"] == 0:
        print("Nessun utente trovato.")
        return

    # 2. Configura Concorrenza
    # Telegram accetta circa 30 msg/sec. Mettiamo un semaforo a 25 per sicurezza.
    semaphore = asyncio.Semaphore(25) 
    
    # 3. Avvia Invio Massivo
    logging.info("Inizio broadcast...")
    
    async with aiohttp.ClientSession() as session:
        tasks = []
        for user in users:
            task = asyncio.create_task(send_worker(session, user, semaphore))
            tasks.append(task)
        
        # Attende che tutti i task finiscano
        await asyncio.gather(*tasks)

    # 4. Report Finale
    duration = time.time() - stats["start_time"]
    print("\n\n" + "="*40)
    print("📊 REPORT FINALE BROADCAST")
    print("="*40)
    print(f"👥 Totale Utenti DB:  {stats['total']}")
    print(f"✅ Inviati con successo: {stats['sent']}")
    print(f"❌ Totale Errori:      {stats['errors']}")
    print(f"   🚫 Bot Bloccato:    {stats['blocked']}")
    print(f"   🗑️ Account Eliminati: {stats['deleted']}")
    print("-" * 40)
    print(f"⏱️ Tempo impiegato:    {duration:.2f} secondi")
    print(f"⚡ Velocità media:     {stats['total']/duration:.2f} msg/sec")
    print("="*40)

if __name__ == "__main__":
    try:
        # Loop policy fix per Windows (se usi Windows)
        # asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy()) 
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\n🛑 Broadcast interrotto manualmente.")