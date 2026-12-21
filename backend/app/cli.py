import argparse
import asyncio
import json
from app.config import get_settings
from app.gpu.service import discover_ranked_offers


async def _offers(limit: int) -> None:
    for item in await discover_ranked_offers(get_settings(), limit=limit):
        print(json.dumps(item.model_dump(mode='json'), indent=2))


def main() -> None:
    parser = argparse.ArgumentParser(description='VidStudio command line')
    commands = parser.add_subparsers(dest='command', required=True)
    offers = commands.add_parser('offers', help='Search and rank GPU offers (read-only)')
    offers.add_argument('--limit', type=int, default=100)
    args = parser.parse_args()
    if args.command == 'offers':
        asyncio.run(_offers(args.limit))


if __name__ == '__main__':
    main()
