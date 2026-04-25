FROM dhi.io/node:25-debian13-sfw-dev

WORKDIR /app

COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci

COPY frontend /app

CMD ["npm", "run", "dev"]
