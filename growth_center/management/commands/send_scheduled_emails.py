from django.core.management.base import BaseCommand

from growth_center.email_service import send_scheduled_campaigns


class Command(BaseCommand):
    help = 'Send approved email campaigns that are due.'

    def add_arguments(self, parser):
        parser.add_argument('--limit', type=int, default=None)

    def handle(self, *args, **options):
        results = send_scheduled_campaigns(limit=options['limit'])
        if not results:
            self.stdout.write(self.style.SUCCESS('No scheduled email campaigns are due.'))
            return
        for key, result in results:
            if 'error' in result:
                self.stdout.write(self.style.WARNING(f'{key}: {result["error"]}'))
            else:
                self.stdout.write(self.style.SUCCESS(f'{key}: {result["sent"]} sent, {result["failed"]} failed'))
