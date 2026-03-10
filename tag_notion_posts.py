from dotenv import load_dotenv

from services.notion_tagging import run_tagging


def main() -> None:
    load_dotenv(".env")
    run_tagging()


if __name__ == "__main__":
    main()
