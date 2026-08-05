# Admin panel backup

The complete admin panel immediately before the from-scratch rebuild is preserved by Git at commit:

`4abb2a329f661a6d5dbf37c611d353faca7accc2`

Backed-up production files:

- `src/templates/admin.html`
- `src/static/css/admin.css`
- `src/static/js/admin.js`

The failed first redesign remains recoverable from the working-tree diff recorded during the rebuild session. The commit above is the clean pre-redesign production source and is the backup that should be used for restoration.

No API route or backend service is part of the visual replacement.
