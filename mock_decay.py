# ==============================================================================
# SEKCJA 1: KONFIGURACJA SYMULATORA ESP32 I PAMIĘĆ RAM ZWIERZAKA
# Definiuje adres endpointu synchronizacji (/api/esp32/sync), interwał tykania
# zegara (5s) oraz lokalny słownik statystyk udający pamięć RAM płytki ESP32.
# ==============================================================================
import time
import requests

BASE_URL = "http://127.0.0.1:8000"
SYNC_URL = f"{BASE_URL}/api/esp32/sync"
TICK_INTERVAL_SECONDS = 5

# Lokalne statystyki dokładnie takie jak w klasie Tamagotchi w main.cpp (ESP32)
# 100 = najedzony/pełny/super, 0 = pusto/krytycznie
local_pet = {
    "hunger": 100,       # glod
    "hydration": 100,    # nawodnienie
    "happiness": 100,    # szczescie
    "energy": 100,       # energia
    "is_sleeping": False,
    "age": 0,
    "feeds_count": 0,
    "drinks_count": 0,
    "plays_count": 0,
    "sleeps_count": 0,
    "temperature": 24.5,
    "light": 2100,
    "too_cold": False,
    "too_hot": False,
}


# ==============================================================================
# SEKCJA 2: LOGIKA OBLICZEŃ I WYKONYWANIA ZDALNYCH KOMEND Z DASHBOARDU WWW
# Przelicza ogólny nastrój (ten sam wzór co na ESP32) oraz realizuje akcje
# odebrane z kolejki serwera (FEED, WATER, PLAY, SLEEP, ICE_CREAM, HOT_TEA).
# ==============================================================================
def recalc_mood():
    """Ten sam wzór co na ESP32: (glod + nawodnienie + energia + szczescie * 2) // 5."""
    return (
        local_pet["hunger"]
        + local_pet["hydration"]
        + local_pet["energy"]
        + local_pet["happiness"] * 2
    ) // 5


def apply_remote_command(cmd: str) -> str:
    """Wykonuje zdalną komendę opieki dokładnie według logiki ESP32 (main.cpp)."""
    if cmd == "SLEEP":
        local_pet["is_sleeping"] = not local_pet["is_sleeping"]
        if local_pet["is_sleeping"]:
            local_pet["sleeps_count"] += 1
        return "ESP32_EXECUTED_SLEEP"

    # Tak jak na ESP32: gdy stworek śpi, inne akcje są zablokowane
    if local_pet["is_sleeping"]:
        print(f"[ESP32] ZZZ... Pominięto komendę {cmd}, ponieważ zwierzak śpi.")
        return "ESP32_SLEEPING_BLOCKED"

    if cmd == "FEED":
        local_pet["hunger"] = min(100, local_pet["hunger"] + 20)
        local_pet["feeds_count"] += 1
    elif cmd == "WATER":
        local_pet["hydration"] = min(100, local_pet["hydration"] + 20)
        local_pet["drinks_count"] += 1
    elif cmd == "PLAY":
        local_pet["happiness"] = min(100, local_pet["happiness"] + 20)
        local_pet["energy"] = max(0, local_pet["energy"] - 10)
        local_pet["plays_count"] += 1
    elif cmd == "ICE_CREAM":
        local_pet["too_hot"] = False
    elif cmd == "HOT_TEA":
        local_pet["too_cold"] = False

    return f"ESP32_EXECUTED_{cmd}"


# ==============================================================================
# SEKCJA 3: KOMUNIKACJA HTTP Z SERWEREM I GŁÓWNA PĘTLA ZEGARA BIOLOGICZNEGO
# Co 5 sekund symuluje upływ czasu (spadek statystyk lub regenerację energii
# podczas snu), wysyła raport na /api/esp32/sync i wykonuje odebrane komendy.
# ==============================================================================
def send_sync(action: str = "ESP32_CLOCK_DECAY"):
    payload = {
        **local_pet,
        "mood": recalc_mood(),
        "action": action,
    }
    response = requests.post(SYNC_URL, json=payload, timeout=5)
    response.raise_for_status()
    return response.json()


def simulate_esp32_clock():
    """Symuluje pracę mikrokontrolera ESP32 (przyspieszony zegar + dwukierunkowa synchronizacja)."""
    print("=== Symulator mikrokontrolera ESP32 (Dopasowany 1:1 do main.cpp) ===")
    print(f"Adres docelowy API: {SYNC_URL}")
    print("Naciśnij Ctrl+C, aby zatrzymać symulator.\n")

    try:
        while True:
            time.sleep(TICK_INTERVAL_SECONDS)

            # Upływ czasu (przyspieszony względem 1s na ESP32, żeby było od razu widać zmiany na testach)
            local_pet["age"] += TICK_INTERVAL_SECONDS
            local_pet["hydration"] = max(0, local_pet["hydration"] - 5)
            local_pet["hunger"] = max(0, local_pet["hunger"] - 4)
            local_pet["happiness"] = max(0, local_pet["happiness"] - 3)

            if local_pet["is_sleeping"]:
                local_pet["energy"] = min(100, local_pet["energy"] + 8)
            else:
                local_pet["energy"] = max(0, local_pet["energy"] - 3)

            try:
                data = send_sync("ESP32_CLOCK_DECAY")
                stats = data.get("pet_stats", {})
                commands = data.get("commands", [])

                print(
                    f"[ESP32_SYNC] Food={stats.get('hunger')}, Water={stats.get('hydration')}, "
                    f"Happy={stats.get('happiness')}, Energy={stats.get('energy')}, "
                    f"Mood={stats.get('mood')} | {stats.get('condition')}"
                )

                # Wykonujemy wszystkie komendy odebrane w odpowiedzi z serwera
                for cmd in commands:
                    action_name = apply_remote_command(cmd)
                    after = send_sync(action_name).get("pet_stats", {})
                    print(
                        f"  -> [{action_name}] Nowy stan: Food={after.get('hunger')}, "
                        f"Water={after.get('hydration')}, Happy={after.get('happiness')}, "
                        f"Energy={after.get('energy')}, Sleep={after.get('is_sleeping')}"
                    )

            except requests.exceptions.RequestException as err:
                print(f"[BŁĄD POŁĄCZENIA ESP32 -> SERWER] {err}")

    except KeyboardInterrupt:
        print("\n[ESP32] Zatrzymano symulator.")


if __name__ == "__main__":
    simulate_esp32_clock()
