from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from typing import Optional
import sqlite3
from datetime import datetime

# Inicjalizacja frameworka serwera webowego (Week 3)
app = FastAPI(title="Virtual Pet Companion API")
DB_NAME = "tamagotchi.db"

# --- WEEK 5: Parsowanie, walidacja zakresu 0-100 oraz wyliczanie kondycji (condition) ---
def clamp_stat(value: int) -> int:
    """Pilnuje zakresu 0-100 dla pojedynczej statystyki zwierzaka."""
    return max(0, min(100, int(value)))

def calculate_condition(health: int, hunger: int, mood: int) -> str:
    """Wylicza ogólny stan (condition) zwierzaka: CRITICAL, STARVING, SAD, HAPPY, NORMAL."""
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

# --- WEEK 3: Połączenie z bazą danych i definicja schematu (health, hunger, mood + event logs) ---
def init_db():
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    
    # Schemat tabeli ze statystykami zwierzaka (health, hunger, mood, condition)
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
    
    # Migracja istniejącej bazy danych (dodanie kolumny condition, jeśli brakuje)
    cursor.execute("PRAGMA table_info(pet_stats)")
    existing_columns = [column[1] for column in cursor.fetchall()]
    if "condition" not in existing_columns:
        cursor.execute("ALTER TABLE pet_stats ADD COLUMN condition TEXT NOT NULL DEFAULT 'NORMAL'")
    
    # Schemat tabeli z historią zdarzeń (event logs)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS event_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            event_type TEXT NOT NULL,
            description TEXT NOT NULL,
            timestamp TEXT NOT NULL
        )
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

# Struktura zapytania JSON do aktualizacji stanu zwierzaka
class PetUpdateRequest(BaseModel):
    health: Optional[int] = None
    hunger: Optional[int] = None
    mood: Optional[int] = None
    action: Optional[str] = "REMOTE_CARE_COMMAND"

# --- WEEK 4: Endpointy REST API do odczytu i aktualizacji stanu ---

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
    
    # Week 5: Parsowanie i walidacja przychodzących statystyk (zakres 0-100) oraz wyliczanie condition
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
