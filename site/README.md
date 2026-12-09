# Personal site

A minimal, dependency-free personal website: **Home**, **About**, and **Contact**.
Plain HTML + one CSS file + a small script for the contact form. Supports light and dark mode
and works on phones.

```
site/
├── index.html    Homepage
├── about.html    About page
├── contact.html  Contact form
├── contact.js    Form validation and sending
└── styles.css    All styling
```

## Preview locally

```bash
cd site
python3 -m http.server 8000
# open http://localhost:8000
```

## Make it yours

1. **Name and text** – search for `Your Name` in the three `.html` files and replace the
   placeholder copy (intro, "Currently" list, bio, experience).
2. **Social links** – update the GitHub/LinkedIn URLs in each page's footer.
3. **Colors and fonts** – edit the variables at the top of `styles.css` (`--accent` is the link color).

## Turn on the contact form

A static site can't send email by itself, so the form posts to a form service.

1. Create a free form at a service such as [Formspree](https://formspree.io) and copy its endpoint URL.
2. In `contact.js`, set `FORM_ENDPOINT` to that URL and `FALLBACK_EMAIL` to your address.

Until `FORM_ENDPOINT` is set, the form still validates input and then opens the visitor's
email app with the message pre-filled. A hidden "honeypot" field quietly drops most spam bots.

## Deploy

Any static host works. For GitHub Pages: repository **Settings → Pages**, deploy from your branch,
and choose the `/site` folder (or move these files to `/docs`, which Pages offers directly).
