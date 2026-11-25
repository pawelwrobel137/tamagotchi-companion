from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel
from typing import Optional
import sqlite3
from datetime import datetime

#inicjalizacja frameworka serwera webowego (Week 3)
app = FastAPI(title="Virtual Pet Companion API")
DB_NAME = "tamagotchi.db"

#parsowanie, walidacja zakresu 0-100 oraz wyliczanie kondycji (condition) ---
def clamp_stat(value: int) -> int:
    return max(0, min(100, int(value)))

def calculate_condition(health: int, hunger: int, mood: int) -> str:
    #wyliczanie stanu zwierzaka
    if health <= 30:
        return "CRITICAL"
    elif hunger >= 80:
        return "STARVING"
    elif mood <= 30:
        return "SAD"
    elif health >= 70 and hunger <= 30 and mood >= 70:
        return "HAPPY"
    else:
        return "NORMAL"

#połączenie z bazą danych i definicja schematu (health, hunger, mood + event logs) ---
def init_db():
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    
    #schemat tabeli ze statystykami zwierzaka (health, hunger, mood, condition)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS pet_stats (
            id INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            health INTEGER NOT NULL,
            hunger INTEGER NOT NULL,
            mood INTEGER NOT NULL,
            condition TEXT NOT NULL DEFAULT 'NORMAL',
            last_updated TEXT NOT NULL
        )
    """)
    
    #migracja istniejącej bazy danych (dodanie kolumny condition, jeśli brakuje)
    cursor.execute("PRAGMA table_info(pet_stats)")
    existing_columns = [column[1] for column in cursor.fetchall()]
    if "condition" not in existing_columns:
        cursor.execute("ALTER TABLE pet_stats ADD COLUMN condition TEXT NOT NULL DEFAULT 'NORMAL'")
    
    #schemat tabeli z historią zdarzeń (event logs)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS event_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            event_type TEXT NOT NULL,
            description TEXT NOT NULL,
            timestamp TEXT NOT NULL
        )
    """)

    # --- WEEK 7: Tabela kolejki komend opieki (Feed, Play, Sleep) dla klienta zewnętrznego ---
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS command_queue (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            command TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'PENDING',
            created_at TEXT NOT NULL
        )
    """)

    # --- WEEK 8: Prosta tabela użytkowników do logowania i rejestracji ---
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL
        )
    """)
    # domyślne konto studenckie: login admin, hasło 123
    cursor.execute("""
        INSERT OR IGNORE INTO users (username, password)
        VALUES ('admin', '123')
    """)
    
    # Stworzenie zwierzaka ze startowymi statystykami, jeśli baza jest pusta
    cursor.execute("SELECT COUNT(*) FROM pet_stats")
    if cursor.fetchone()[0] == 0:
        now = datetime.now().isoformat()
        initial_condition = calculate_condition(100, 20, 90)
        cursor.execute("""
            INSERT INTO pet_stats (id, name, health, hunger, mood, condition, last_updated)
            VALUES (1, 'TamaBot', 100, 20, 90, ?, ?)
        """, (initial_condition, now))
        cursor.execute("""
            INSERT INTO event_logs (event_type, description, timestamp)
            VALUES ('SYSTEM_INIT', 'Initialized virtual pet with default stats.', ?)
        """, (now,))
    else:
        # Synchronizacja pola condition dla istniejącego rekordu zwierzaka
        cursor.execute("SELECT health, hunger, mood FROM pet_stats WHERE id = 1")
        row = cursor.fetchone()
        if row:
            synced_condition = calculate_condition(
                clamp_stat(row[0]), clamp_stat(row[1]), clamp_stat(row[2])
            )
            cursor.execute("UPDATE pet_stats SET condition = ? WHERE id = 1", (synced_condition,))
        
    conn.commit()
    conn.close()

# Uruchomienie bazy przy starcie serwera
init_db()

# Modele zapytań JSON (Pydantic)
class PetUpdateRequest(BaseModel):
    health: Optional[int] = None
    hunger: Optional[int] = None
    mood: Optional[int] = None
    action: Optional[str] = "REMOTE_CARE_COMMAND"

class CommandRequest(BaseModel):
    command: str

class RenameRequest(BaseModel):
    name: str

class AuthRequest(BaseModel):
    username: str
    password: str

# --- WEEK 6: Widok głównego dashboardu webowego ---
@app.get("/")
def serve_dashboard():
    return FileResponse("index.html")

# --- WEEK 4 & 5: Endpointy REST API do odczytu i aktualizacji stanu ---

@app.get("/api/pet")
def get_pet_state():
    """Endpoint GET do odczytu aktualnych statystyk zwierzaka."""
    conn = sqlite3.connect(DB_NAME)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM pet_stats WHERE id = 1")
    pet = cursor.fetchone()
    conn.close()
    
    if not pet:
        raise HTTPException(status_code=404, detail="Pet not found")
    
    pet_data = dict(pet)
    pet_data["condition"] = calculate_condition(
        clamp_stat(pet_data["health"]),
        clamp_stat(pet_data["hunger"]),
        clamp_stat(pet_data["mood"])
    )
    return pet_data

@app.post("/api/pet/update")
def update_pet_state(update: PetUpdateRequest):
    """Endpoint POST do aktualizacji statystyk zwierzaka i zapisu w event logs."""
    conn = sqlite3.connect(DB_NAME)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    
    cursor.execute("SELECT * FROM pet_stats WHERE id = 1")
    current = cursor.fetchone()
    if not current:
        conn.close()
        raise HTTPException(status_code=404, detail="Pet not found")
    
    # walidacja przychodzących statystyk (zakres 0-100) oraz wyliczanie condition
    raw_health = update.health if update.health is not None else current["health"]
    raw_hunger = update.hunger if update.hunger is not None else current["hunger"]
    raw_mood = update.mood if update.mood is not None else current["mood"]
    
    new_health = clamp_stat(raw_health)
    new_hunger = clamp_stat(raw_hunger)
    new_mood = clamp_stat(raw_mood)
    new_condition = calculate_condition(new_health, new_hunger, new_mood)
    action_type = (update.action or "REMOTE_CARE_COMMAND").strip() or "REMOTE_CARE_COMMAND"
    now = datetime.now().isoformat()
    
    cursor.execute("""
        UPDATE pet_stats
        SET health = ?, hunger = ?, mood = ?, condition = ?, last_updated = ?
        WHERE id = 1
    """, (new_health, new_hunger, new_mood, new_condition, now))
    
    log_desc = (
        f"Stats updated -> health: {new_health}, hunger: {new_hunger}, "
        f"mood: {new_mood}, condition: {new_condition}"
    )
    cursor.execute("""
        INSERT INTO event_logs (event_type, description, timestamp)
        VALUES (?, ?, ?)
    """, (action_type, log_desc, now))
    
    conn.commit()
    conn.close()
    
    return {
        "status": "success",
        "message": "Virtual pet state updated",
        "pet_stats": {
            "health": new_health,
            "hunger": new_hunger,
            "mood": new_mood,
            "condition": new_condition,
            "last_updated": now
        }
    }

@app.get("/api/logs")
def get_event_logs():
    """Endpoint GET do przeglądania logów historycznych (event logs)."""
    conn = sqlite3.connect(DB_NAME)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM event_logs ORDER BY id DESC")
    logs = [dict(row) for row in cursor.fetchall()]
    conn.close()
    return {"event_logs": logs}

# --- WEEK 7: Kolejkowanie akcji opieki (Feed, Play, Sleep) z dashboardu dla ESP32 ---

@app.post("/api/commands")
def queue_care_command(req: CommandRequest):
    """Dodaje akcję (FEED, PLAY, SLEEP) z dashboardu WWW do kolejki w bazie danych."""
    cmd = req.command.strip().upper()
    if cmd not in ["FEED", "PLAY", "SLEEP"]:
        raise HTTPException(status_code=400, detail="Unsupported command")

    now = datetime.now().isoformat()
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()

    cursor.execute("""
        INSERT INTO command_queue (command, status, created_at)
        VALUES (?, 'PENDING', ?)
    """, (cmd, now))

    cursor.execute("""
        INSERT INTO event_logs (event_type, description, timestamp)
        VALUES ('REMOTE_CARE_QUEUED', ?, ?)
    """, (f"User queued {cmd} action from web dashboard", now))

    conn.commit()
    conn.close()
    return {"status": "success", "queued_command": cmd}

@app.get("/api/commands")
def get_pending_commands():
    """Zwraca listę oczekujących komend w kolejce (do podglądu na stronie WWW)."""
    conn = sqlite3.connect(DB_NAME)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM command_queue WHERE status = 'PENDING' ORDER BY id ASC")
    pending = [dict(row) for row in cursor.fetchall()]
    conn.close()
    return {"pending_commands": pending}

@app.post("/api/commands/fetch")
def fetch_commands_for_client():
    """Endpoint dla klienta zewnętrznego (ESP32 / mock_decay.py) pobierający i oznaczający komendy jako wykonane."""
    conn = sqlite3.connect(DB_NAME)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()

    cursor.execute("SELECT id, command FROM command_queue WHERE status = 'PENDING' ORDER BY id ASC")
    rows = cursor.fetchall()
    commands = [row["command"] for row in rows]

    if rows:
        cursor.execute("UPDATE command_queue SET status = 'EXECUTED' WHERE status = 'PENDING'")
        conn.commit()

    conn.close()
    return {"commands": commands}

# --- WEEK 8: Logowanie/rejestracja użytkownika oraz zmiana imienia zwierzaka ---

@app.post("/api/login")
def login_user(auth: AuthRequest):
    """Proste logowanie użytkownika (domyślnie: admin / 123)."""
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute(
        "SELECT id FROM users WHERE username = ? AND password = ?",
        (auth.username.strip(), auth.password)
    )
    user = cursor.fetchone()
    conn.close()

    if not user:
        raise HTTPException(status_code=401, detail="Invalid username or password")
    return {"status": "success", "username": auth.username.strip()}

@app.post("/api/register")
def register_user(auth: AuthRequest):
    """Prosta rejestracja nowego użytkownika w bazie SQLite."""
    username = auth.username.strip()
    if not username or not auth.password:
        raise HTTPException(status_code=400, detail="Username and password required")

    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    try:
        cursor.execute(
            "INSERT INTO users (username, password) VALUES (?, ?)",
            (username, auth.password)
        )
        conn.commit()
    except sqlite3.IntegrityError:
        conn.close()
        raise HTTPException(status_code=400, detail="User already exists")

    conn.close()
    return {"status": "success", "username": username}

@app.post("/api/pet/rename")
def rename_pet(req: RenameRequest):
    """Zmiana imienia zwierzaka z poziomu dashboardu (Week 8)."""
    new_name = req.name.strip()
    if not new_name:
        raise HTTPException(status_code=400, detail="Pet name cannot be empty")

    now = datetime.now().isoformat()
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()

    cursor.execute("UPDATE pet_stats SET name = ?, last_updated = ? WHERE id = 1", (new_name, now))
    cursor.execute("""
        INSERT INTO event_logs (event_type, description, timestamp)
        VALUES ('PET_RENAME', ?, ?)
    """, (f"Changed pet name to '{new_name}'", now))

    conn.commit()
    conn.close()
    return {"status": "success", "name": new_name}
