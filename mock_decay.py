import time
import requests

BASE_URL = "http://127.0.0.1:8000"
UPDATE_URL = f"{BASE_URL}/api/pet/update"
FETCH_COMMANDS_URL = f"{BASE_URL}/api/commands/fetch"
TICK_INTERVAL_SECONDS = 5

# Lokalne statystyki trzymane w pamięci (symulacja pamięci RAM mikrokontrolera ESP32)
local_pet_stats = {
    "health": 100,
    "hunger": 20,
    "mood": 90
}


def apply_remote_command(cmd: str):
    """Wykonuje zdalną komendę opieki (FEED, PLAY, SLEEP) pobraną z kolejki serwera (Week 7)."""
    if cmd == "FEED":
        local_pet_stats["hunger"] = max(0, local_pet_stats["hunger"] - 30)
        local_pet_stats["mood"] = min(100, local_pet_stats["mood"] + 5)
    elif cmd == "PLAY":
        local_pet_stats["mood"] = min(100, local_pet_stats["mood"] + 25)
        local_pet_stats["hunger"] = min(100, local_pet_stats["hunger"] + 5)
    elif cmd == "SLEEP":
        local_pet_stats["health"] = min(100, local_pet_stats["health"] + 20)
        local_pet_stats["mood"] = min(100, local_pet_stats["mood"] + 10)

    payload = {
        "health": local_pet_stats["health"],
        "hunger": local_pet_stats["hunger"],
        "mood": local_pet_stats["mood"],
        "action": f"ESP32_EXECUTED_{cmd}"
    }
    res = requests.post(UPDATE_URL, json=payload, timeout=5)
    res.raise_for_status()
    stats = res.json().get("pet_stats", {})
    print(
        f"[ESP32_EXECUTED_{cmd}] Odebrano rozkaz z WWW -> "
        f"health={stats.get('health')}, hunger={stats.get('hunger')}, "
        f"mood={stats.get('mood')} | condition={stats.get('condition')}"
    )


def simulate_esp32_clock():
    """Symuluje wewnętrzny zegar ESP32 oraz odbieranie komend z kolejki serwera."""
    print("=== Symulator mikrokontrolera ESP32 (Week 5-8) ===")
    print(f"Adres docelowy API: {BASE_URL}")
    print(f"Stan początkowy ESP32: {local_pet_stats}")
    print("Naciśnij Ctrl+C, aby zatrzymać symulator.\n")

    try:
        while True:
            time.sleep(TICK_INTERVAL_SECONDS)

            try:
                # 1. Sprawdzenie, czy w kolejce na serwerze czekają komendy z dashboardu WWW (Week 7)
                cmd_res = requests.post(FETCH_COMMANDS_URL, timeout=5)
                if cmd_res.ok:
                    commands = cmd_res.json().get("commands", [])
                    for cmd in commands:
                        apply_remote_command(cmd)

                # 2. Pogarszanie statystyk co 5 sekund (zegar ESP32 - Week 5):
                # - głód +10
                # - nastrój -5
                # - przy głodzie >= 80 zdrowie -10
                local_pet_stats["hunger"] = min(100, local_pet_stats["hunger"] + 10)
                local_pet_stats["mood"] = max(0, local_pet_stats["mood"] - 5)

                if local_pet_stats["hunger"] >= 80:
                    local_pet_stats["health"] = max(0, local_pet_stats["health"] - 10)

                payload = {
                    "health": local_pet_stats["health"],
                    "hunger": local_pet_stats["hunger"],
                    "mood": local_pet_stats["mood"],
                    "action": "ESP32_CLOCK_DECAY"
                }

                response = requests.post(UPDATE_URL, json=payload, timeout=5)
                response.raise_for_status()
                data = response.json()
                server_stats = data.get("pet_stats", {})
                print(
                    f"[ESP32_CLOCK_DECAY] Wysłano raport -> "
                    f"health={server_stats.get('health')}, "
                    f"hunger={server_stats.get('hunger')}, "
                    f"mood={server_stats.get('mood')} | "
                    f"condition={server_stats.get('condition')}"
                )
            except requests.exceptions.RequestException as err:
                print(f"[BŁĄD POŁĄCZENIA ESP32 -> SERWER] Nie udało się połączyć: {err}")

    except KeyboardInterrupt:
        print("\n[ESP32] Zatrzymano symulator zegara.")


if __name__ == "__main__":
    simulate_esp32_clock()
