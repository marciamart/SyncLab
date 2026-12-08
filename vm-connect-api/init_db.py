from app.database import DB_PATH, init_db


if __name__ == "__main__":
    init_db()
    print(f"Banco SQLite inicializado em: {DB_PATH}")
