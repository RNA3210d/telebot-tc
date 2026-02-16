import asyncio
import psutil
import time
import platform
import subprocess
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ApplicationBuilder, CommandHandler, ContextTypes, CallbackQueryHandler

BOT_TOKEN = "ENTER HERE" 
CHAT_ID = ENTER HERE

CPU_LIMIT = 80
RAM_LIMIT = 80
CHECK_INTERVAL = 7
ALERT_COOLDOWN = 300
DASHBOARD_REFRESH = 7

last_cpu_alert = 0
last_ram_alert = 0
dashboard_message = None
current_page = "dashboard"



SERVICES = [
    "qbittorrent",
    "syncthing",
    "influxdb",
    "docker",
    "cron",
    "dropbear",
    "tailscaled",
    "dietpi-vpn",
    "fail2ban",
    "dietpi-cloudshell",
    "copyparty",
    "wg-quick@wg0",
]


# -------------------------
# UI helpers
# -------------------------
def bar(percent, length=16):
    filled = int(length * percent / 100)
    return "█" * filled + "░" * (length - filled)


def status_icon(percent):
    if percent < 50:
        return "🟢"
    elif percent < 80:
        return "🟡"
    return "🔴"


def main_keyboard():
    keyboard = [
        [InlineKeyboardButton("System Stats Refresh", callback_data="refresh")],
        [InlineKeyboardButton("WireGuard", callback_data="wg")],
        [InlineKeyboardButton("Services", callback_data="svc")],
    ]
    return InlineKeyboardMarkup(keyboard)


# -------------------------
# Stats
# -------------------------
def get_wireguard_stats():
    try:
        out = subprocess.check_output(["wg", "show"], text=True)
        return "```\n" + out[:3900] + "\n```"
    except Exception as e:
        return f"WireGuard error: {e}"


def get_service_pid(service):
    try:
        pid = subprocess.check_output(
            ["systemctl", "show", service, "--property=MainPID"],
            text=True
        ).strip()

        pid = int(pid.split("=")[1])
        return pid if pid > 0 else None
    except:
        return None
def get_services_dashboard():
    lines = ["*Services*", "----------------"]

    for svc in SERVICES:
        try:
            state = subprocess.check_output(
                ["systemctl", "is-active", svc],
                text=True
            ).strip()
        except:
            state = "unknown"

        icon = "🟢" if state == "active" else "🔴"

        pid = get_service_pid(svc)

        if pid:
            try:
                p = psutil.Process(pid)
                cpu = p.cpu_percent(interval=0.1)
                mem = p.memory_percent()
            except:
                cpu = 0
                mem = 0
        else:
            cpu = 0
            mem = 0

        lines.append(
            f"{icon} `{svc}`  CPU:{cpu:.1f}%  MEM:{mem:.1f}%"
        )

    return "\n".join(lines)




def get_temp():
    try:
        with open("/sys/class/hwmon/hwmon2/temp1_input") as f:
            return int(f.read()) / 1000
    except:
        return None


def get_stats():
    cpu = psutil.cpu_percent(interval=1)
    mem = psutil.virtual_memory().percent
    disk = psutil.disk_usage('/').percent
    kernel = platform.platform()

    temp = get_temp()
    temp_line = f"Core Temp: `{temp:.1f}°C`\n" if temp else ""

    uptime_seconds = int(time.time() - psutil.boot_time())
    hours, remainder = divmod(uptime_seconds, 3600)
    minutes, _ = divmod(remainder, 60)
    days, hours = divmod(hours, 24)
    uptime = f"{days}d {hours}h {minutes}m"

    net = psutil.net_io_counters()
    rx = net.bytes_recv / (1024 * 1024 * 1024)
    tx = net.bytes_sent / (1024 * 1024 * 1024)

    return (
        "*Server Dashboard*\n"
        "----------------\n"
        f"Kernel: `{kernel}`\n"
        f"Uptime: `{uptime}`\n\n"
        f"CPU {status_icon(cpu)} [{bar(cpu)}] {cpu}%\n"
        f"RAM {status_icon(mem)} [{bar(mem)}] {mem}%\n"
        f"Disk {status_icon(disk)} [{bar(disk)}] {disk}%\n\n"
        "*Network*\n"
        "----------------\n"
        f"RX: `{rx:.2f}` GB\n"
        f"TX: `{tx:.2f}` GB\n\n"
        "*Thermals*\n"
        "----------------\n"
        f"{temp_line}"
    )


# -------------------------
# Commands
# -------------------------
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    global dashboard_message, current_page

    current_page = "dashboard"

    dashboard_message = await update.message.reply_text(
        get_stats(),
        reply_markup=main_keyboard(),
        parse_mode="Markdown",
    )



async def status(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(get_stats(), parse_mode="Markdown")


async def wgstat(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(get_wireguard_stats(), parse_mode="Markdown")


# -------------------------
# Buttons
# -------------------------
async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    global current_page

    query = update.callback_query
    await query.answer()

    if query.data == "refresh":
        current_page = "dashboard"
        await query.edit_message_text(
            get_stats(),
            reply_markup=main_keyboard(),
            parse_mode="Markdown",
        )

    elif query.data == "wg":
        current_page = "wg"
        await query.edit_message_text(
            get_wireguard_stats(),
            reply_markup=main_keyboard(),
            parse_mode="Markdown",
        )

    elif query.data == "svc":
        current_page = "svc"
        await query.edit_message_text(
            get_services_dashboard(),
            reply_markup=main_keyboard(),
            parse_mode="Markdown",
        )


# -------------------------
# Monitor alerts
# -------------------------
async def monitor(app):
    global last_cpu_alert, last_ram_alert

    while True:
        cpu = psutil.cpu_percent()
        ram = psutil.virtual_memory().percent
        now = asyncio.get_event_loop().time()

        if cpu > CPU_LIMIT and now - last_cpu_alert > ALERT_COOLDOWN:
            await app.bot.send_message(CHAT_ID, f"🔴 HIGH CPU: {cpu}%")
            last_cpu_alert = now

        if ram > RAM_LIMIT and now - last_ram_alert > ALERT_COOLDOWN:
            await app.bot.send_message(CHAT_ID, f"🔴 HIGH RAM: {ram}%")
            last_ram_alert = now

        await asyncio.sleep(CHECK_INTERVAL)


# -------------------------
# Dashboard auto-refresh
# -------------------------
async def dashboard_loop():
    global dashboard_message, current_page

    while True:
        if dashboard_message:
            try:
                if current_page == "dashboard":
                    text = get_stats()

                elif current_page == "wg":
                    text = get_wireguard_stats()

                elif current_page == "svc":
                    text = get_services_dashboard()

                else:
                    text = None

                if text:
                    await dashboard_message.edit_text(
                        text,
                        reply_markup=main_keyboard(),
                        parse_mode="Markdown",
                    )

            except:
                pass

        await asyncio.sleep(DASHBOARD_REFRESH)


async def post_init(app):
    asyncio.create_task(monitor(app))
    asyncio.create_task(dashboard_loop())
    await app.bot.send_message(CHAT_ID, "Server monitor online!")


# -------------------------
# App
# -------------------------
app = ApplicationBuilder().token(BOT_TOKEN).post_init(post_init).build()

app.add_handler(CommandHandler("start", start))
app.add_handler(CommandHandler("status", status))
app.add_handler(CommandHandler("wgstat", wgstat))
app.add_handler(CallbackQueryHandler(button_handler))

app.run_polling()
