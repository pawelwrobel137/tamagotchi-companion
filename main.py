# ==============================================================================
# SEKCJA 1: IMPORTY I KONFIGURACJA SERWERA FASTAPI (CORS + BAZA DANYCH)
# Inicjalizuje aplikację webową FastAPI, ustawia nazwę pliku bazy SQLite oraz
# włącza CORS, aby urządzenia w sieci lokalnej (ESP32, telefon, laptop) mogły
# swobodnie łączyć się z API.
# ==============================================================================
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import Optional
import sqlite3
import hashlib
import hmac
import os
from datetime import datetime

app = FastAPI(title="Virtual Pet Companion API")
DB_NAME = "tamagotchi.db"

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ==============================================================================
# SEKCJA 2: BEZPIECZEŃSTWO — HASHOWANIE HASEŁ Z SOLĄ (PBKDF2-HMAC-SHA256)
# Odpowiada za bezpieczne przechowywanie haseł użytkowników. Każde hasło dostaje
# unikalną, losową 16-bajtową sól i jest hashowane 100 000 razy algorytmem SHA-256.
# Weryfikacja używa hmac.compare_digest (ochrona przed atakami czasowymi).
# ==============================================================================
def hash_password(password: str, salt_hex: Optional[str] = None) -> tuple[str, str]:
    """Tworzy losową sól (jeśli nie podano) i zwraca krotkę (salt_hex, hash_hex)."""
    if salt_hex is None:
        salt_bytes = os.urandom(16)
        salt_hex = salt_bytes.hex()
    else:
        salt_bytes = bytes.fromhex(salt_hex)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt_bytes, 100_000)
    return salt_hex, dk.hex()


def verify_password(password: str, salt_hex: str, stored_hash_hex: str) -> bool:
    """Weryfikuje hasło użytkownika przy użyciu zapisanej soli i bezpiecznego porównania."""
    _, computed_hash = hash_password(password, salt_hex)
    return hmac.compare_digest(computed_hash, stored_hash_hex)


# ==============================================================================
# SEKCJA 3: LOGIKA BIZNESOWA ZWIERZAKA (WALIDACJA 0-100, NASTRÓJ, KONDYCJA)
# Pilnuje, aby wszystkie statystyki mieściły się w zakresie 0-100, wylicza
# ogólny nastrój (wzór identyczny jak na ESP32) oraz określa stan zwierzaka
# (CRITICAL, STARVING, THIRSTY, SLEEPING, SAD, HAPPY, NORMAL).
# ==============================================================================
def clamp_stat(value: int) -> int:
    """Przycina pojedynczą statystykę do bezpiecznego przedziału 0-100."""
    return max(0, min(100, int(value)))


def calculate_mood(hunger: int, hydration: int, energy: int, happiness: int) -> int:
    """Wzór identyczny jak na ESP32 (main.cpp): (glod + nawodnienie + energia + szczescie * 2) / 5."""
    return clamp_stat((hunger + hydration + energy + (happiness * 2)) // 5)


def calculate_condition(
    hunger: int,
    hydration: int,
    happiness: int,
    energy: int,
    mood: int,
    is_sleeping: bool = False,
) -> str:
    """
    Wylicza ogólny stan zwierzaka zgodnie z logiką ESP32
    (gdzie 100 = najedzony/pełny/super, 0 = pusto/krytycznie).
    """
    if mood < 20 or hunger <= 15 or hydration <= 15 or energy <= 10:
        return "CRITICAL"
    elif hunger <= 30:
        return "STARVING"
    elif hydration <= 30:
        return "THIRSTY"
    elif is_sleeping:
        return "SLEEPING"
    elif mood < 40 or happiness <= 30:
        return "SAD"
    elif mood >= 80:
        return "HAPPY"
    else:
        return "NORMAL"


# ==============================================================================
# SEKCJA 4: BAZA DANYCH SQLITE — SCHEMAT TABEL I AUTOMATYCZNE MIGRACJE
# Tworzy przy starcie serwera 4 tabele:
#   1. pet_stats     - aktualny stan zwierzaka, liczniki i odczyty czujników ESP32
#   2. event_logs    - historia wszystkich zmian i akcji opieki
#   3. command_queue - kolejka zdalnych komend z WWW dla ESP32 (PENDING/EXECUTED)
#   4. users         - konta użytkowników z hashem hasła i solą (domyślnie admin/123)
# ==============================================================================
def init_db():
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()

    # 1. Tabela ze statystykami zwierzaka (dopasowana 1:1 do klasy Tamagotchi + czujników z ESP32)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS pet_stats (
            id INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            hunger INTEGER NOT NULL DEFAULT 100,
            hydration INTEGER NOT NULL DEFAULT 100,
            happiness INTEGER NOT NULL DEFAULT 100,
            energy INTEGER NOT NULL DEFAULT 100,
            mood INTEGER NOT NULL DEFAULT 100,
            is_sleeping INTEGER NOT NULL DEFAULT 0,
            age INTEGER NOT NULL DEFAULT 0,
            feeds_count INTEGER NOT NULL DEFAULT 0,
            drinks_count INTEGER NOT NULL DEFAULT 0,
            plays_count INTEGER NOT NULL DEFAULT 0,
            sleeps_count INTEGER NOT NULL DEFAULT 0,
            temperature REAL NOT NULL DEFAULT 25.0,
            light INTEGER NOT NULL DEFAULT 2000,
            too_cold INTEGER NOT NULL DEFAULT 0,
            too_hot INTEGER NOT NULL DEFAULT 0,
            condition TEXT NOT NULL DEFAULT 'HAPPY',
            last_updated TEXT NOT NULL
        )
    """)

    # Bezpieczna migracja starej bazy danych z poprzednich tygodni (dodanie brakujących kolumn)
    cursor.execute("PRAGMA table_info(pet_stats)")
    existing_pet_cols = [column[1] for column in cursor.fetchall()]
    pet_migrations = [
        ("hydration", "INTEGER NOT NULL DEFAULT 100"),
        ("happiness", "INTEGER NOT NULL DEFAULT 100"),
        ("energy", "INTEGER NOT NULL DEFAULT 100"),
        ("is_sleeping", "INTEGER NOT NULL DEFAULT 0"),
        ("age", "INTEGER NOT NULL DEFAULT 0"),
        ("feeds_count", "INTEGER NOT NULL DEFAULT 0"),
        ("drinks_count", "INTEGER NOT NULL DEFAULT 0"),
        ("plays_count", "INTEGER NOT NULL DEFAULT 0"),
        ("sleeps_count", "INTEGER NOT NULL DEFAULT 0"),
        ("temperature", "REAL NOT NULL DEFAULT 25.0"),
        ("light", "INTEGER NOT NULL DEFAULT 2000"),
        ("too_cold", "INTEGER NOT NULL DEFAULT 0"),
        ("too_hot", "INTEGER NOT NULL DEFAULT 0"),
        ("condition", "TEXT NOT NULL DEFAULT 'HAPPY'"),
    ]
    for col_name, col_def in pet_migrations:
        if col_name not in existing_pet_cols:
            cursor.execute(f"ALTER TABLE pet_stats ADD COLUMN {col_name} {col_def}")

    # 2. Tabela z historią zdarzeń (event logs)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS event_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            event_type TEXT NOT NULL,
            description TEXT NOT NULL,
            timestamp TEXT NOT NULL
        )
    """)

    # 3. Tabela kolejki komend opieki z dashboardu dla ESP32
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS command_queue (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            command TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'PENDING',
            created_at TEXT NOT NULL
        )
    """)

    # 4. Tabela użytkowników z szyfrowaniem hasła (hash PBKDF2-SHA256 + losowa sól)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            salt TEXT NOT NULL
        )
    """)

    # Migracja starej tabeli users z Week 8 (gdzie była kolumna plain-text `password`)
    cursor.execute("PRAGMA table_info(users)")
    existing_user_cols = [column[1] for column in cursor.fetchall()]
    if "password_hash" not in existing_user_cols or "salt" not in existing_user_cols:
        if "password_hash" not in existing_user_cols:
            cursor.execute("ALTER TABLE users ADD COLUMN password_hash TEXT NOT NULL DEFAULT ''")
        if "salt" not in existing_user_cols:
            cursor.execute("ALTER TABLE users ADD COLUMN salt TEXT NOT NULL DEFAULT ''")
        if "password" in existing_user_cols:
            cursor.execute("SELECT id, password FROM users WHERE password_hash = '' OR salt = ''")
            old_users = cursor.fetchall()
            for uid, plain_pw in old_users:
                salt_hex, pw_hash = hash_password(plain_pw or "123")
                cursor.execute(
                    "UPDATE users SET password_hash = ?, salt = ?, password = '' WHERE id = ?",
                    (pw_hash, salt_hex, uid),
                )

    # Domyślne konto: login admin, hasło 123 (zapisane bezpiecznie jako hash + sól)
    cursor.execute("SELECT id FROM users WHERE username = 'admin'")
    if cursor.fetchone() is None:
        salt_hex, pw_hash = hash_password("123")
        if "password" in existing_user_cols:
            cursor.execute(
                "INSERT INTO users (username, password, password_hash, salt) VALUES ('admin', '', ?, ?)",
                (pw_hash, salt_hex),
            )
        else:
            cursor.execute(
                "INSERT INTO users (username, password_hash, salt) VALUES ('admin', ?, ?)",
                (pw_hash, salt_hex),
            )

    # Stworzenie zwierzaka ze startowymi statystykami zgodnymi z ESP32 (wszystko = 100)
    cursor.execute("SELECT COUNT(*) FROM pet_stats")
    if cursor.fetchone()[0] == 0:
        now = datetime.now().isoformat()
        cursor.execute("""
            INSERT INTO pet_stats (
                id, name, hunger, hydration, happiness, energy, mood,
                is_sleeping, age, feeds_count, drinks_count, plays_count, sleeps_count,
                temperature, light, too_cold, too_hot, condition, last_updated
            )
            VALUES (1, 'TamaBot', 100, 100, 100, 100, 100, 0, 0, 0, 0, 0, 0, 25.0, 2000, 0, 0, 'HAPPY', ?)
        """, (now,))
        cursor.execute("""
            INSERT INTO event_logs (event_type, description, timestamp)
            VALUES ('SYSTEM_INIT', 'Initialized virtual pet synced with ESP32 schema.', ?)
        """, (now,))

    conn.commit()
    conn.close()


# Uruchomienie inicjalizacji bazy przy starcie serwera
init_db()


# ==============================================================================
# SEKCJA 5: MODELE ZAPYTAŃ JSON (PYDANTIC) I FUNKCJE POMOCNICZE API
# Definiuje dokładną strukturę danych JSON przyjmowanych przez endpointy POST
# oraz funkcje sprawdzające status ONLINE/OFFLINE ESP32 i formatujące odpowiedź.
# ==============================================================================
class PetUpdateRequest(BaseModel):
    # Pola dopasowane do ESP32 (main.cpp)
    hunger: Optional[int] = None        # glod (0-100, 100 = najedzony)
    hydration: Optional[int] = None     # nawodnienie (0-100)
    happiness: Optional[int] = None     # szczescie (0-100)
    energy: Optional[int] = None        # energia (0-100)
    mood: Optional[int] = None          # nastroj (0-100)
    is_sleeping: Optional[bool] = None  # spi
    age: Optional[int] = None           # wiek w sekundach
    feeds_count: Optional[int] = None
    drinks_count: Optional[int] = None
    plays_count: Optional[int] = None
    sleeps_count: Optional[int] = None
    temperature: Optional[float] = None # DS18B20 (°C)
    light: Optional[int] = None         # LDR (0-4095)
    too_cold: Optional[bool] = None     # za_zimno
    too_hot: Optional[bool] = None      # za_cieplo
    action: Optional[str] = "ESP32_SYNC"


class CommandRequest(BaseModel):
    command: str


class RenameRequest(BaseModel):
    name: str


class AuthRequest(BaseModel):
    username: str
    password: str


class AccountUpdateRequest(BaseModel):
    current_username: str
    current_password: str
    new_username: Optional[str] = None
    new_password: Optional[str] = None


# Lista wspieranych akcji opieki (dokładnie jak w menu ESP32)
SUPPORTED_COMMANDS = ["FEED", "WATER", "PLAY", "SLEEP", "ICE_CREAM", "HOT_TEA"]


def check_esp32_online(last_updated_iso: str, timeout_seconds: int = 20) -> bool:
    """Sprawdza, czy ESP32 wysłało aktualizację w ciągu ostatnich 20 sekund."""
    try:
        last_dt = datetime.fromisoformat(last_updated_iso)
        return (datetime.now() - last_dt).total_seconds() <= timeout_seconds
    except ValueError:
        return False


def format_pet_response(row: sqlite3.Row) -> dict:
    """Konwertuje wiersz z tabeli pet_stats na spójny słownik JSON dla frontendu i ESP32."""
    data = dict(row)
    hunger = clamp_stat(data.get("hunger", 100))
    hydration = clamp_stat(data.get("hydration", 100))
    happiness = clamp_stat(data.get("happiness", 100))
    energy = clamp_stat(data.get("energy", 100))
    is_sleeping = bool(data.get("is_sleeping", 0))
    mood = calculate_mood(hunger, hydration, energy, happiness)
    condition = calculate_condition(hunger, hydration, happiness, energy, mood, is_sleeping)

    return {
        "id": data["id"],
        "name": data["name"],
        "hunger": hunger,
        "hydration": hydration,
        "happiness": happiness,
        "energy": energy,
        "mood": mood,
        "is_sleeping": is_sleeping,
        "age": int(data.get("age", 0)),
        "feeds_count": int(data.get("feeds_count", 0)),
        "drinks_count": int(data.get("drinks_count", 0)),
        "plays_count": int(data.get("plays_count", 0)),
        "sleeps_count": int(data.get("sleeps_count", 0)),
        "temperature": round(float(data.get("temperature", 25.0)), 1),
        "light": int(data.get("light", 2000)),
        "too_cold": bool(data.get("too_cold", 0)),
        "too_hot": bool(data.get("too_hot", 0)),
        "condition": condition,
        "last_updated": data["last_updated"],
        "esp32_online": check_esp32_online(data["last_updated"]),
    }


# ==============================================================================
# SEKCJA 6: SERWOWANIE PLIKÓW FRONTENDOWYCH (HTML + BITMAPY OLED Z ESP32)
# Udostępnia główny widok dashboardu (index.html) oraz plik z 22 oryginalnymi
# bitmapami 128x64 z płytki ESP32 (bitmaps.js) do rysowania animacji na canvasie.
# ==============================================================================
@app.get("/")
def serve_dashboard():
    return FileResponse("index.html")


@app.get("/bitmaps.js")
def serve_bitmaps():
    return FileResponse("bitmaps.js", media_type="application/javascript")


# ==============================================================================
# SEKCJA 7: ENDPOINTY REST API — ODCZYT, AKTUALIZACJA I SYNCHRONIZACJA Z ESP32
# Obsługuje odczyt aktualnego stanu (/api/pet), zapisywanie raportów (/api/pet/update),
# dwukierunkową synchronizację z mikrokontrolerem (/api/esp32/sync) oraz historię (/api/logs).
# ==============================================================================
@app.get("/api/pet")
def get_pet_state():
    """Endpoint GET do odczytu aktualnych statystyk zwierzaka i czujników."""
    conn = sqlite3.connect(DB_NAME)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM pet_stats WHERE id = 1")
    pet = cursor.fetchone()
    conn.close()

    if not pet:
        raise HTTPException(status_code=404, detail="Pet not found")

    return format_pet_response(pet)


def _apply_pet_update(update: PetUpdateRequest, fetch_pending_commands: bool = False) -> dict:
    """Wspólna logika aktualizacji bazy dla /api/pet/update oraz /api/esp32/sync."""
    conn = sqlite3.connect(DB_NAME)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()

    cursor.execute("SELECT * FROM pet_stats WHERE id = 1")
    current = cursor.fetchone()
    if not current:
        conn.close()
        raise HTTPException(status_code=404, detail="Pet not found")

    new_hunger = clamp_stat(update.hunger if update.hunger is not None else current["hunger"])
    new_hydration = clamp_stat(update.hydration if update.hydration is not None else current["hydration"])
    new_happiness = clamp_stat(update.happiness if update.happiness is not None else current["happiness"])
    new_energy = clamp_stat(update.energy if update.energy is not None else current["energy"])
    new_sleeping = bool(update.is_sleeping) if update.is_sleeping is not None else bool(current["is_sleeping"])

    new_mood = (
        clamp_stat(update.mood)
        if update.mood is not None
        else calculate_mood(new_hunger, new_hydration, new_energy, new_happiness)
    )
    new_condition = calculate_condition(
        new_hunger, new_hydration, new_happiness, new_energy, new_mood, new_sleeping
    )

    new_age = max(0, int(update.age)) if update.age is not None else int(current["age"])
    new_feeds = max(0, int(update.feeds_count)) if update.feeds_count is not None else int(current["feeds_count"])
    new_drinks = max(0, int(update.drinks_count)) if update.drinks_count is not None else int(current["drinks_count"])
    new_plays = max(0, int(update.plays_count)) if update.plays_count is not None else int(current["plays_count"])
    new_sleeps = max(0, int(update.sleeps_count)) if update.sleeps_count is not None else int(current["sleeps_count"])

    new_temp = round(float(update.temperature), 1) if update.temperature is not None else float(current["temperature"])
    new_light = int(update.light) if update.light is not None else int(current["light"])
    new_too_cold = bool(update.too_cold) if update.too_cold is not None else bool(current["too_cold"])
    new_too_hot = bool(update.too_hot) if update.too_hot is not None else bool(current["too_hot"])

    action_type = (update.action or "ESP32_SYNC").strip() or "ESP32_SYNC"
    now = datetime.now().isoformat()

    # Zapisujemy log w event_logs tylko gdy coś realnie się zmieniło lub gdy to akcja opieki
    stats_changed = (
        new_hunger != current["hunger"]
        or new_hydration != current["hydration"]
        or new_happiness != current["happiness"]
        or new_energy != current["energy"]
        or int(new_sleeping) != int(current["is_sleeping"])
        or new_condition != current["condition"]
        or action_type not in ("ESP32_SYNC", "ESP32_CLOCK_DECAY")
    )

    cursor.execute("""
        UPDATE pet_stats
        SET hunger = ?, hydration = ?, happiness = ?, energy = ?, mood = ?,
            is_sleeping = ?, age = ?, feeds_count = ?, drinks_count = ?,
            plays_count = ?, sleeps_count = ?, temperature = ?, light = ?,
            too_cold = ?, too_hot = ?, condition = ?, last_updated = ?
        WHERE id = 1
    """, (
        new_hunger, new_hydration, new_happiness, new_energy, new_mood,
        int(new_sleeping), new_age, new_feeds, new_drinks,
        new_plays, new_sleeps, new_temp, new_light,
        int(new_too_cold), int(new_too_hot), new_condition, now
    ))

    if stats_changed:
        log_desc = (
            f"Food: {new_hunger}, Water: {new_hydration}, Happy: {new_happiness}, "
            f"Energy: {new_energy}, Mood: {new_mood} | {new_condition}"
            f"{' (Sleeping)' if new_sleeping else ''}"
        )
        cursor.execute("""
            INSERT INTO event_logs (event_type, description, timestamp)
            VALUES (?, ?, ?)
        """, (action_type, log_desc, now))

    commands = []
    if fetch_pending_commands:
        cursor.execute("SELECT id, command FROM command_queue WHERE status = 'PENDING' ORDER BY id ASC")
        rows = cursor.fetchall()
        commands = [row["command"] for row in rows]
        if rows:
            cursor.execute("UPDATE command_queue SET status = 'EXECUTED' WHERE status = 'PENDING'")

    conn.commit()
    cursor.execute("SELECT * FROM pet_stats WHERE id = 1")
    updated_pet = format_pet_response(cursor.fetchone())
    conn.close()

    response_payload = {
        "status": "success",
        "message": "Virtual pet state updated",
        "pet_stats": updated_pet,
    }
    if fetch_pending_commands:
        # Format "|FEED|PLAY|" ułatwia parsowanie na ESP32 bez zewnętrznej biblioteki ArduinoJson
        response_payload["commands"] = commands
        response_payload["commands_str"] = ("|" + "|".join(commands) + "|") if commands else ""

    return response_payload


@app.post("/api/pet/update")
def update_pet_state(update: PetUpdateRequest):
    """Standardowy endpoint POST do aktualizacji statystyk zwierzaka."""
    return _apply_pet_update(update, fetch_pending_commands=False)


@app.post("/api/esp32/sync")
def sync_esp32(update: PetUpdateRequest):
    """
    Jeden prosty endpoint dwukierunkowej synchronizacji dla fizycznego ESP32:
    ESP32 wysyła aktualne statystyki i czujniki, a w odpowiedzi od razu dostaje oczekujące komendy z WWW.
    """
    return _apply_pet_update(update, fetch_pending_commands=True)


@app.get("/api/logs")
def get_event_logs():
    """Endpoint GET do przeglądania logów historycznych (event logs)."""
    conn = sqlite3.connect(DB_NAME)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM event_logs ORDER BY id DESC LIMIT 50")
    logs = [dict(row) for row in cursor.fetchall()]
    conn.close()
    return {"event_logs": logs}


# ==============================================================================
# SEKCJA 8: KOLEJKA ZDALNYCH KOMEND OPIEKI (WWW -> BAZA -> ESP32)
# Umożliwia kolejkowanie akcji z dashboardu (FEED, WATER, PLAY, SLEEP, ICE_CREAM,
# HOT_TEA), podgląd oczekujących komend oraz ich odbiór przez klienta ESP32.
# ==============================================================================
@app.post("/api/commands")
def queue_care_command(req: CommandRequest):
    """Dodaje akcję z dashboardu WWW (FEED, WATER, PLAY, SLEEP, ICE_CREAM, HOT_TEA) do kolejki."""
    cmd = req.command.strip().upper()
    if cmd not in SUPPORTED_COMMANDS:
        raise HTTPException(status_code=400, detail=f"Unsupported command. Allowed: {SUPPORTED_COMMANDS}")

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
    """Endpoint pobierający i oznaczający oczekujące komendy jako EXECUTED."""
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
    return {
        "commands": commands,
        "commands_str": ("|" + "|".join(commands) + "|") if commands else "",
    }


# ==============================================================================
# SEKCJA 9: AUTORYZACJA UŻYTKOWNIKÓW, EDYCJA KONTA I PERSONALIZACJA ZWIERZAKA
# Obsługuje logowanie (/api/login), rejestrację (/api/register), bezpieczną
# edycję loginu/hasła z rotacją soli (/api/account/update) oraz zmianę imienia
# zwierzaka (/api/pet/rename).
# ==============================================================================
@app.post("/api/login")
def login_user(auth: AuthRequest):
    """Logowanie użytkownika z weryfikacją hasła (PBKDF2-SHA256 + sól)."""
    username = auth.username.strip()
    conn = sqlite3.connect(DB_NAME)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    cursor.execute(
        "SELECT id, username, password_hash, salt FROM users WHERE username = ?",
        (username,),
    )
    user = cursor.fetchone()
    conn.close()

    if not user or not verify_password(auth.password, user["salt"], user["password_hash"]):
        raise HTTPException(status_code=401, detail="Invalid username or password")

    return {"status": "success", "username": user["username"]}


@app.post("/api/register")
def register_user(auth: AuthRequest):
    """Rejestracja nowego użytkownika z wygenerowaniem unikalnej soli i hasha hasła."""
    username = auth.username.strip()
    if not username or not auth.password:
        raise HTTPException(status_code=400, detail="Username and password required")

    salt_hex, pw_hash = hash_password(auth.password)
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("PRAGMA table_info(users)")
    cols = [c[1] for c in cursor.fetchall()]

    try:
        if "password" in cols:
            cursor.execute(
                "INSERT INTO users (username, password, password_hash, salt) VALUES (?, '', ?, ?)",
                (username, pw_hash, salt_hex),
            )
        else:
            cursor.execute(
                "INSERT INTO users (username, password_hash, salt) VALUES (?, ?, ?)",
                (username, pw_hash, salt_hex),
            )
        conn.commit()
    except sqlite3.IntegrityError:
        conn.close()
        raise HTTPException(status_code=400, detail="User already exists")

    conn.close()
    return {"status": "success", "username": username}


@app.post("/api/account/update")
def update_account(req: AccountUpdateRequest):
    """Edycja loginu oraz/lub hasła z panelu użytkownika (generuje nową sól przy zmianie hasła)."""
    current_username = req.current_username.strip()
    new_username = (req.new_username or "").strip()
    new_password = req.new_password or ""

    if not new_username and not new_password:
        raise HTTPException(status_code=400, detail="Provide a new username or new password")

    conn = sqlite3.connect(DB_NAME)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    cursor.execute(
        "SELECT id, username, password_hash, salt FROM users WHERE username = ?",
        (current_username,),
    )
    user = cursor.fetchone()

    if not user or not verify_password(req.current_password, user["salt"], user["password_hash"]):
        conn.close()
        raise HTTPException(status_code=401, detail="Current password is incorrect")

    final_username = new_username if new_username else user["username"]
    final_salt = user["salt"]
    final_hash = user["password_hash"]

    if new_password:
        final_salt, final_hash = hash_password(new_password)

    try:
        cursor.execute(
            "UPDATE users SET username = ?, password_hash = ?, salt = ? WHERE id = ?",
            (final_username, final_hash, final_salt, user["id"]),
        )
        conn.commit()
    except sqlite3.IntegrityError:
        conn.close()
        raise HTTPException(status_code=400, detail="New username is already taken")

    conn.close()
    return {
        "status": "success",
        "message": "Account updated successfully",
        "username": final_username,
    }


@app.post("/api/pet/rename")
def rename_pet(req: RenameRequest):
    """Zmiana imienia zwierzaka z poziomu dashboardu."""
    new_name = req.name.strip()
    if not new_name:
        raise HTTPException(status_code=400, detail="Pet name cannot be empty")

    now = datetime.now().isoformat()
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()

    cursor.execute("UPDATE pet_stats SET name = ? WHERE id = 1", (new_name,))
    cursor.execute("""
        INSERT INTO event_logs (event_type, description, timestamp)
        VALUES ('PET_RENAME', ?, ?)
    """, (f"Changed pet name to '{new_name}'", now))

    conn.commit()
    conn.close()
    return {"status": "success", "name": new_name}
