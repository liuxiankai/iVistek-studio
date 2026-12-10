import js from '@eslint/js'
import ts from 'typescript-eslint'
import globals from 'globals'
export default ts.config({ignores:['**/node_modules/**','**/dist/**','var/**']},js.configs.recommended,...ts.configs.recommended,{files:['src/**/*.{ts,tsx}'],languageOptions:{globals:globals.browser}})
