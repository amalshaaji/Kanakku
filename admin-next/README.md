# KanakkuPro Admin UI

Separate Next.js presentation layer for platform administrators. Authentication,
staff authorization and sessions remain owned by Django.

Set BACKEND_URL to the Django origin, then run npm install and npm run dev.
The UI links to Django's staff login and admin console until JSON admin
endpoints are introduced; it does not duplicate credentials or bypass authorization.
