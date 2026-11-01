import time
import requests

API_URL = "http://127.0.0.1:8000/api/pet/update"
TICK_INTERVAL_SECONDS = 5

# Lokalne statystyki trzymane w pamięci (symulacja pamięci RAM mikrokontrolera ESP32)
local_pet_stats = {
    "health": 100,
    "hunger": 20,
    "mood": 90
}


def simulate_esp32_clock():
    """Symuluje wewnętrzny zegar ESP32 pogarszający statystyki zwierzaka w czasie."""
    print("=== Symulator mikrokontrolera ESP32 (Week 5: Clock Decay) ===")
    print(f"Adres docelowy API: {API_URL}")
    print(f"Stan początkowy ESP32: {local_pet_stats}")
    print("Naciśnij Ctrl+C, aby zatrzymać symulator.\n")

    try:
        while True:
            time.sleep(TICK_INTERVAL_SECONDS)

            # Pogarszanie statystyk co 5 sekund z pilnowaniem zakresu 0-100:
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

            try:
                response = requests.post(API_URL, json=payload, timeout=5)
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
                print(f"[BŁĄD POŁĄCZENIA ESP32 -> SERWER] Nie udało się wysłać raportu: {err}")

    except KeyboardInterrupt:
        print("\n[ESP32] Zatrzymano symulator zegara.")


if __name__ == "__main__":
    simulate_esp32_clock()
