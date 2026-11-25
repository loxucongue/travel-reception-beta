import {defineConfig} from 'vite';
export default defineConfig({base:'/__reception_beta/',server:{proxy:{'/__reception_beta/api':{target:'http://127.0.0.1:8019',rewrite:p=>p.replace('/__reception_beta','')}}}});
