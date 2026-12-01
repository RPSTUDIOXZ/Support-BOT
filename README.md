<div align="center">

# 🤖 Super Support Bot

**A powerful, 24/7 Telegram Support & Admin Management Bot.**

[![Python](https://img.shields.io/badge/Python-3.13+-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![Telegram](https://img.shields.io/badge/Telegram-Bot-26A5E4?style=for-the-badge&logo=telegram&logoColor=white)](https://core.telegram.org/bots/api)
[![Railway](https://img.shields.io/badge/Deployed%20on-Railway-131415?style=for-the-badge&logo=railway&logoColor=white)](https://railway.app/)
[![SQLite](https://img.shields.io/badge/Database-SQLite-003B57?style=for-the-badge&logo=sqlite&logoColor=white)](https://www.sqlite.org/)

</div>

---

## 📝 About The Project

**Super Support Bot** is designed to streamline user communications and provide an efficient support ticketing system directly through Telegram. Built with scalability and ease of use in mind, it features a fully functional Admin Panel, automatic block detection, and robust user management.

### ✨ Key Features

*   👑 **Admin Control Panel:** Manage bans, broadcasts, and view detailed statistics.
*   📨 **Pending Messages:** Saves admin replies automatically if a user blocks the bot, sending them when unblocked.
*   🛡️ **Block Detection:** Detects when users block the bot and logs the history.
*   🚫 **Blacklist & Anti-Spam:** Automatically deletes messages containing inappropriate words.
*   📊 **Analytics & Export:** Export user data to CSV and track active users/feedback.
*   💾 **Persistent Database:** SQLite integration with Railway volume support for data safety.
*   🌐 **100% Webhook-less:** Uses Long Polling with auto-retry for maximum stability.

---

## 🛠️ Tech Stack

*   **Language:** Python 3.13
*   **Library:** [python-telegram-bot](https://github.com/python-telegram-bot/python-telegram-bot) (v21.7+)
*   **Database:** SQLite3
*   **Hosting:** Railway
*   **Scheduler:** APScheduler

---

## 🚀 Setup & Deployment

This bot is optimized for deployment on platforms like **Railway**.

1. **Clone the repository:**
   ```bash
   git clone https://github.com/RPSTUDIOXZ/Support.git
   cd Support
