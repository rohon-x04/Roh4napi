⚡ Roh4nAPI

A Modular API Platform Built for Developers.

<p align="center">
  <img src="https://img.shields.io/badge/Roh4nAPI-v6-8A2BE2?style=for-the-badge" alt="Roh4nAPI">
  <img src="https://img.shields.io/badge/Python-3.10+-blue?style=for-the-badge&logo=python" alt="Python">
  <img src="https://img.shields.io/badge/Database-PostgreSQL-316192?style=for-the-badge&logo=postgresql" alt="PostgreSQL">
  <img src="https://img.shields.io/badge/Deployment-Render-46E3B7?style=for-the-badge&logo=render" alt="Render">
</p><p align="center">
  A unified API platform combining multiple services into one modular, developer-friendly system.
</p>---

✨ About

Roh4nAPI is a modular API platform designed to bring different API services together under one project.

It provides an organized plugin architecture, centralized API infrastructure, database integration and deployment support.

The goal is simple: make API services easier to manage, extend and maintain.

🚀 Features

- Modular plugin-based architecture.
- Multiple API integrations.
- YouTube-related services.
- Song search and music utilities.
- Waifu API services.
- NSFW detection integration.
- Proxy management support.
- API-key authentication infrastructure.
- PostgreSQL database support.
- MongoDB integration for supported services.
- Render deployment configuration.
- Interactive API documentation through Swagger.
- Independent backend integrations.

📦 API Services

Service| Base Endpoint
Roh4n YouTube| "/roh4n-yt"
Songs API| "/songs"
Waifus API| "/waifus"
NSFW API| "/nsfw"
YouTube Backend| "/youtube"
Proxy API| "/proxy"

«Available routes and operations depend on the installed plugin and its configuration. Visit "/docs" for the interactive API documentation.»

🏗️ Project Structure

Roh4napi/
│
├── core/
│   ├── plugin_manager.py
│   └── proxy_rotation.py
│
├── plugins/
│   ├── youtube.py
│   ├── roh4n_yt.py
│   └── ...
│
├── integrations/
│   ├── roh4n_nsfw_backend/
│   ├── roh4n_songs_backend/
│   ├── roh4n_yt_backend/
│   ├── youtube_backend/
│   └── waifus_source/
│
├── requirements.txt
├── .env.example
├── render.yaml
├── start.sh
├── README.md
└── .gitignore

The structure above describes the main project components; individual files may vary between releases.

⚙️ Installation

1. Clone the repository

git clone https://github.com/rohon-x04/Roh4napi.git
cd Roh4napi

2. Create a virtual environment

python -m venv venv

Activate it:

Linux / Termux

source venv/bin/activate

Windows

venv\Scripts\activate

3. Install dependencies

pip install --upgrade pip
pip install -r requirements.txt

4. Configure environment variables

Create your environment file:

cp .env.example .env

Configure the required credentials and database settings.

Never publish your private ".env" file.

5. Start the API

If the project includes the startup script:

chmod +x start.sh
./start.sh

Otherwise, use the application's configured ASGI entry point.

🗄️ Database Configuration

Roh4nAPI supports database integrations for persistent application data.

Database| Purpose
PostgreSQL| API-key storage and supported plugin data
MongoDB| Existing YouTube backend integration
SQLite| Local database fallback where supported

PostgreSQL

Configure your database connection using:

DATABASE_URL=your_postgresql_connection_url

For Render, use the internal database connection URL when the service and database are in the same region.

Additional database variables may be required by individual plugins.

☁️ Render Deployment

Roh4nAPI includes Render deployment configuration.

Deployment steps

1. Push the project to GitHub.
2. Open the Render dashboard.
3. Create a PostgreSQL database.
4. Create a Web Service or deploy using the repository's Blueprint configuration.
5. Connect your GitHub repository.
6. Configure the required environment variables.
7. Deploy the application.

After deployment, your API will be available at:

https://your-service-name.onrender.com

Documentation:

https://your-service-name.onrender.com/docs

🔐 Security

Security is important when operating a public API.

- Keep API keys private.
- Never commit ".env" files.
- Use strong database credentials.
- Configure authentication where supported.
- Restrict administrative operations.
- Use trusted proxy providers.
- Do not expose private database URLs.
- Keep dependencies updated.

🧩 Plugin Architecture

Roh4nAPI uses a modular architecture to organize API integrations.

Each plugin can provide its own routes and functionality.

The plugin manager handles supported plugin registration and application mounting.

This makes it easier to maintain existing integrations and introduce new services without unnecessarily modifying unrelated components.

📖 API Documentation

Once the API is running, explore its interactive documentation:

/docs

OpenAPI schema:

/openapi.json

The documentation exposes the endpoints registered by the running application.

🛠️ Development

Contributions and improvements are welcome.

Before making changes:

1. Keep plugin integrations independent.
2. Avoid modifying unrelated modules.
3. Preserve existing API compatibility where possible.
4. Test changes before deployment.
5. Never commit credentials or private configuration.

⚖️ Credits & Licensing

Roh4nAPI is an independent API integration project.

Third-party libraries, SDKs and upstream components remain subject to their respective licenses and attribution requirements.

Please review the included license and upstream documentation before redistributing or modifying third-party components.

👨‍💻 Project

Project: Roh4nAPI
Developer / Maintainer: rohon-x04
GitHub: https://github.com/rohon-x04/Roh4napi

---

<p align="center">
  <b>ROH4NAPI</b>
  <br>
  Built for developers. Designed to grow.
  <br><br>
  ⭐ Star the repository if you find it useful.
</p>
