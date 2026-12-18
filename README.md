<div align="center">

# 🤖 QeYsAr-Dev Telegram Project Manager

### 💡 From Telegram Post To Professional Project Management

**🐍 Python • 🤖 Telegram Bot • 🔗 GitHub • 📖 README • ☁️ Cloudflare Worker • 💾 Persistent Storage**

<p>
  <a href="https://github.com/QeYsAr-Dev/QeYsAr-Dev-Telegram-Project-Manager">
    <img src="https://img.shields.io/badge/GitHub-QeYsAr--Dev%20Telegram%20Project%20Manager-black?style=for-the-badge&logo=github" alt="GitHub">
  </a>
  <img src="https://img.shields.io/badge/Python-3.13-blue?style=for-the-badge&logo=python" alt="Python">
  <img src="https://img.shields.io/badge/aiogram-3.x-purple?style=for-the-badge" alt="aiogram">
  <img src="https://img.shields.io/badge/Cloudflare-Worker-orange?style=for-the-badge&logo=cloudflare" alt="Cloudflare">
  <a href="https://github.com/QeYsAr-Dev/QeYsAr-Dev-Telegram-Project-Manager/actions/workflows/tests.yml"><img src="https://github.com/QeYsAr-Dev/QeYsAr-Dev-Telegram-Project-Manager/actions/workflows/tests.yml/badge.svg?branch=main" alt="Q Buttons Tests"></a>
</p>

<p>
  A professional Telegram bot for validating, organizing, and managing software project posts through Telegram, GitHub, and README verification.
</p>

</div>

---

## 📖 About

**QeYsAr-Dev Telegram Project Manager** is a professional Python-based Telegram bot designed to organize and manage software projects directly through Telegram.

The bot guides users through a structured workflow:

**Telegram Post → GitHub Repository → README → Confirmation → Project Registration**

After successful verification, the bot updates the Telegram post with dedicated buttons for the project's **GitHub Repository** and **README**.

The project also includes a custom **Cloudflare Worker Relay** that acts as an intermediary between the local Python application and the Telegram Bot API.

> **A structured workflow for turning Telegram project posts into validated, organized, and reusable project records.**

---

## ✨ Features

* 🤖 **Professional Telegram Bot Workflow**
* 📱 **Telegram Post Validation**
* 🔐 **Telegram Chat Access Verification**
* 🔗 **GitHub Repository Validation**
* 📖 **README Validation**
* ♻️ **Duplicate Project Detection**
* 🔍 **Duplicate Telegram Post Detection**
* 🔗 **Duplicate GitHub Repository Detection**
* 📚 **Duplicate README Detection**
* ✅ **Project Confirmation Flow**
* 🎛️ **Inline Confirmation Buttons**
* 🔘 **Automatic GitHub & README Buttons**
* 💾 **Persistent FSM Storage**
* 🗂️ **Persistent Project Registry**
* 🧠 **State-Based Conversation Management**
* 🛡️ **Validation & Error Handling**
* ☁️ **Cloudflare Worker Telegram Relay**
* 🧪 **Automated Test Suite**
* 🎨 **Professional Telegram Message Formatting**
* ▶️ **Windows Start/Stop Scripts**

---

## 🔄 Project Workflow

```text
                         ┌────────────────────┐
                         │       /start       │
                         └─────────┬──────────┘
                                   │
                                   ▼
                         ┌────────────────────┐
                         │   Telegram Post    │
                         │      Validation    │
                         └─────────┬──────────┘
                                   │
                                   ▼
                         ┌────────────────────┐
                         │ GitHub Repository  │
                         │      Validation    │
                         └─────────┬──────────┘
                                   │
                                   ▼
                         ┌────────────────────┐
                         │     README.md      │
                         │      Validation    │
                         └─────────┬──────────┘
                                   │
                                   ▼
                         ┌────────────────────┐
                         │    Confirmation    │
                         │ ✅ Confirm / ❌ Cancel │
                         └─────────┬──────────┘
                                   │
                                   ▼
                         ┌────────────────────┐
                         │ Project Registry   │
                         │      Storage       │
                         └─────────┬──────────┘
                                   │
                                   ▼
                         ┌────────────────────┐
                         │ Update Telegram    │
                         │       Post         │
                         └─────────┬──────────┘
                                   │
                                   ▼
                         ┌────────────────────┐
                         │ 🔗 GitHub Button   │
                         │ 📖 README Button   │
                         └────────────────────┘
```

---

## 🧩 Architecture

```text
Telegram User
      │
      ▼
Telegram Bot
      │
      ▼
Python Application
      │
      ├── Handlers
      ├── Services
      ├── Validators
      ├── Persistent FSM
      └── Project Registry
      │
      ▼
Cloudflare Worker Relay
      │
      ▼
Telegram Bot API
```

### Core Components

| Component            | Responsibility                                  |
| :------------------- | :---------------------------------------------- |
| 🤖 Telegram Bot      | User interaction and workflow                   |
| 🧩 Handlers          | Process conversation states and user actions    |
| ⚙️ Services          | Business logic and external API communication   |
| ✅ Validators         | Validate Telegram, GitHub, and README URLs      |
| 💾 FSM Storage       | Persist conversation state                      |
| 🗂️ Registry         | Store and detect registered projects            |
| ☁️ Cloudflare Worker | Relay requests to Telegram API                  |
| 🧪 Tests             | Verify project behavior and prevent regressions |

---

## ☁️ Cloudflare Worker Relay

The project uses a lightweight **Cloudflare Worker Relay** between the local Python application and Telegram.

The Worker:

* receives Telegram Bot API requests
* validates a private relay key
* forwards requests to Telegram
* returns Telegram's response
* keeps the Python application's network layer separated from Telegram

### Why Was It Needed?

During development, direct communication from the local Python environment to Telegram was affected by network connectivity restrictions.

The Cloudflare Worker provided a lightweight intermediary endpoint without requiring the Python application itself to be publicly hosted.

### Important Limitation

The Cloudflare Worker **does not host or run the Python bot**.

The current architecture remains local-first:

```text
Your Computer
     │
     ├── Python Bot
     │
     └── Cloudflare Worker Relay
                   │
                   ▼
             Telegram API
```

Therefore, the computer running the Python bot must remain powered on and the Python process must remain active.

The Worker alone cannot keep the bot alive.

---

## 🌐 Why Not A Fully Online 24/7 Server?

The current system was intentionally designed around a local Python application plus a Cloudflare relay.

To make it fully online and independent of the user's computer, the Python application itself would need to run continuously on a server or cloud runtime.

A production deployment could use:

* ☁️ A continuously running cloud application
* 🐳 Docker-based deployment
* 🌐 Webhook-based Telegram updates
* 🗄️ SQLite/PostgreSQL instead of local JSON persistence
* 🔐 Production secret management
* 📊 Monitoring and logging
* 🚀 CI/CD deployment

The current architecture provides a stable development and personal-use environment while leaving a clear path toward full production deployment.

---

## 🛠️ Tech Stack

<div align="center">

### 🐍 Programming

`Python 3.13` • `aiogram 3` • `Pydantic` • `python-dotenv`

### 🤖 Telegram

`Telegram Bot API` • `InlineKeyboardMarkup` • `FSM`

### ☁️ Infrastructure

`Cloudflare Workers` • `Wrangler`

### 💾 Storage

`JSON` • `Persistent FSM` • `Project Registry`

### 🧪 Development

`pytest` • `pytest-asyncio` • `Ruff` • `mypy`

</div>

---

## 📂 Project Structure

```text
QeYsAr-Dev-Telegram-Project-Manager/
│
├── 📄 README.md
├── 📄 LICENSE
├── 📄 pyproject.toml
├── 📄 requirements.txt
├── 📄 requirements-dev.txt
├── 📄 .env.example
├── 📄 .gitignore
│
├── 🖥️ control_panel.py
├── ▶️ start_bot.bat
├── ⛔ stop_bot.bat
│
├── ☁️ telegram-relay/
│   ├── wrangler.jsonc
│   └── src/
│       └── index.js
│
├── 🤖 src/
│   └── bot/
│       ├── bot_factory.py
│       ├── config.py
│       ├── main.py
│       │
│       ├── database/
│       ├── handlers/
│       ├── middlewares/
│       ├── models/
│       ├── services/
│       ├── states/
│       ├── utils/
│       └── validators/
│
└── 🧪 tests/
```

---

## 🚀 Getting Started

### 1️⃣ Clone The Repository

```bash
git clone https://github.com/QeYsAr-Dev/QeYsAr-Dev-Telegram-Project-Manager.git
```

### 2️⃣ Navigate To The Project

```bash
cd QeYsAr-Dev-Telegram-Project-Manager
```

### 3️⃣ Create A Virtual Environment

```bash
python -m venv .venv
```

### 4️⃣ Activate The Environment

#### Windows PowerShell

```powershell
.\.venv\Scripts\Activate.ps1
```

### 5️⃣ Install Dependencies

```powershell
pip install -r requirements.txt
```

For development dependencies:

```powershell
pip install -r requirements-dev.txt
```

### 6️⃣ Configure Environment Variables

Copy `.env.example` to `.env`.

```env
BOT_TOKEN=your_bot_token
TELEGRAM_RELAY_URL=https://your-worker.workers.dev
TELEGRAM_RELAY_KEY=your_private_relay_key
```

Never commit the real `.env` file or expose your Bot Token or Relay Key.

### 7️⃣ Start The Bot

```powershell
.\.venv\Scripts\python.exe -m bot.main
```

Or:

```powershell
.\start_bot.bat
```

### 8️⃣ Stop The Bot

```powershell
.\stop_bot.bat
```

---

## 🧪 Running Tests

Run the complete test suite:

```powershell
.\.venv\Scripts\python.exe -m pytest tests -q
```

The latest verified test result is published in GitHub Actions.

---

## 📋 Validation Coverage

| Area                 | Purpose                                     |
| :------------------- | :------------------------------------------ |
| 🤖 Bot Factory       | Telegram bot creation                       |
| ⚙️ Configuration     | Environment configuration                   |
| 🔄 Project Flow      | Conversation state transitions              |
| 💾 FSM Service       | Persistent state management                 |
| 🗄️ FSM Storage      | JSON-backed FSM storage                     |
| 🔗 GitHub Service    | Repository verification                     |
| 📱 Telegram Service  | Telegram post and access validation         |
| 📖 README Validation | README URL validation                       |
| 🧾 Registry          | Project persistence and duplicate detection |
| 🎛️ Handlers         | Telegram interaction flow                   |
| ⌨️ Keyboard          | Project button generation                   |
| 🧩 Middleware        | Persistent state integration                |
| 🧪 Persistence       | Persistent project/state behavior           |
| ☁️ Relay Config      | Cloudflare Worker integration               |

---

## 🔐 Security

* 🔒 Secrets are loaded through environment variables.
* 🚫 `.env` is excluded from Git.
* 🔑 Cloudflare Relay authentication uses a private relay key.
* 🧹 Runtime data is excluded from source control.
* 🛡️ Telegram, GitHub, and README inputs are validated.
* ⚠️ Telegram Bot Tokens must never be committed publicly.
* 🔐 Production deployments should use a dedicated secret-management solution.

---

## ☁️ Hostless Deployment

See [Hostless deployment instructions](docs/HOSTLESS_DEPLOYMENT.md) for the Standalone Worker configuration and persistent storage requirements.

---

## 📈 Current Status

<div align="center">

### 🟢 Functional & Actively Developed

The current version successfully supports the complete local workflow for:

**Telegram Post → GitHub → README → Confirmation → Project Registration → Telegram Post Update**

</div>

---

## 🔮 Future Improvements

* [ ] ☁️ Deploy the Python bot to a permanent cloud runtime
* [ ] 🌐 Introduce Telegram webhook-based processing
* [ ] 📊 Add an administrative dashboard
* [ ] 👤 Add user and permission management
* [ ] 📈 Add project analytics
* [ ] 🗄️ Migrate from JSON to SQLite/PostgreSQL
* [ ] 🧾 Add project editing and version history
* [ ] 🔔 Add notifications and monitoring
* [ ] 🎛️ Expand interactive Telegram menus
* [ ] 🧪 Add deeper integration tests
* [ ] 🚀 Add GitHub Actions CI/CD
* [ ] 📦 Add production deployment configuration

---

## 🧠 What This Project Demonstrates

This project combines several real-world software engineering concepts:

* 🐍 Python application architecture
* 🤖 Telegram Bot API integration
* 🧩 State-based application workflows
* 💾 Persistent state management
* 🔗 GitHub API integration
* 📖 Repository and README validation
* ♻️ Duplicate detection
* ☁️ Cloudflare Worker networking
* 🔐 Environment-based secret management
* 🧪 Automated testing
* 🛡️ Defensive error handling
* 📦 Modular project structure

> **From a simple Telegram idea to a structured, tested, and extensible project-management system.**

---

## 👨‍💻 Author

<div align="center">

### QeYsAr

**🐍 Python Developer | 🤖 AI Enthusiast | 💻 Developer**

<a href="https://github.com/QeYsAr-Dev">
  <img src="https://img.shields.io/badge/GitHub-QeYsAr--Dev-black?style=for-the-badge&logo=github" alt="GitHub Profile">
</a>

</div>

---

## ⭐ Support

<div align="center">

### ⭐ If you like this project, consider giving it a star!

**Keep Learning. Keep Building. Keep Creating. 🚀**

</div>
