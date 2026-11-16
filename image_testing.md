# Image integration test rules
- Always use base64-encoded images for all tests and requests.
- Accepted formats: JPEG, PNG, WEBP only. No SVG, BMP, HEIC.
- Do not upload blank, solid-color, or uniform images; every image must have real visual features.
- If the image is not PNG/JPEG/WEBP, transcode it first and re-detect the MIME type after any conversion.
- For animated images use the first frame only.
- Resize large images to reasonable bounds.
