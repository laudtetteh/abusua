FROM node:20-alpine

WORKDIR /app
ENV NEXT_TELEMETRY_DISABLED=1

COPY web/package.json /app/package.json
RUN npm install --no-audit --no-fund
COPY web/next.config.mjs /app/next.config.mjs
COPY web/app/page.tsx /app/app/page.tsx

# Keep the scaffold self-contained without expanding the first-slice file set.
RUN printf '%s\n' \
  'import type { ReactNode } from "react";' \
  '' \
  'export default function RootLayout({ children }: Readonly<{ children: ReactNode }>) {' \
  '  return <html lang="en"><body>{children}</body></html>;' \
  '}' > /app/app/layout.tsx

RUN npm run build
ENV NODE_ENV=production

EXPOSE 3000
CMD ["npm", "run", "start"]
