import {defineConfig} from 'vite';
import react from '@vitejs/plugin-react';
import tailwind from '@tailwindcss/vite';
// API_TARGET lets the dev server talk to the Docker API (e.g. http://127.0.0.1:8001).
const api = process.env.API_TARGET ?? 'http://127.0.0.1:8000';
export default defineConfig({plugins:[react(),tailwind()],server:{proxy:{'/api':api,'/logs':api,'/maintenance':api,'/ws':{target:api.replace(/^http/,'ws'),ws:true}}}});
