/* Small Windows host for the bundled Python runtime, never a shell command. */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdio.h>
#include <stdlib.h>
#include <wchar.h>

#define PATH_CAP 32768
typedef int (__cdecl *PythonMain)(int, wchar_t **);

static int fail(const wchar_t *message, int code, BOOL interactive) {
    fwprintf(stderr, L"%ls (code %d)\n", message, code);
    if (interactive) {
        MessageBoxW(NULL,
            L"程序启动失败，请查看控制台中的详细原因。\n\n"
            L"服务端首次启动会创建本机配置和凭据。工位端请先按 README.md 导入配对文件。\n\n"
            L"请保留整个发布目录，不要单独移动或重命名 EXE。",
            L"iVistek Studio", MB_OK | MB_ICONERROR);
    }
    return code ? code : 1;
}

int wmain(int argc, wchar_t **argv) {
    wchar_t root[PATH_CAP], python[PATH_CAP], library[PATH_CAP];
    wchar_t script[PATH_CAP], config[PATH_CAP], role[32];
    DWORD console_processes[2];
    DWORD console_mode;
    /* A detached/background runner can own a hidden console. Never show a modal
       dialog when stderr is redirected to a log or pipe. */
    BOOL interactive = GetConsoleMode(GetStdHandle(STD_ERROR_HANDLE), &console_mode)
        && GetConsoleProcessList(console_processes, 2) == 1;
    DWORD length = GetModuleFileNameW(NULL, root, PATH_CAP);
    if (!length || length >= PATH_CAP - 64) {
        return fail(L"Cannot locate the application directory.", 2, interactive);
    }
    wchar_t *filename = wcsrchr(root, L'\\');
    if (!filename || wcslen(filename + 1) >= 32) {
        return fail(L"Invalid executable name.", 2, interactive);
    }
    wcscpy(role, filename + 1);
    *filename = L'\0';
    wchar_t *extension = wcsrchr(role, L'.');
    if (extension) *extension = L'\0';
    BOOL product = !wcscmp(role, L"iVistek-server") || !wcscmp(role, L"iVistek-station");
    if (wcscmp(role, L"platform") && wcscmp(role, L"trainer") &&
        wcscmp(role, L"inference") && wcscmp(role, L"station") && !product) {
        return fail(L"Keep the original executable name: platform, trainer, inference or station.", 2, interactive);
    }
    swprintf(python, PATH_CAP, L"%ls\\runtime\\python.exe", root);
    swprintf(library, PATH_CAP, L"%ls\\runtime\\python313.dll", root);
    swprintf(script, PATH_CAP, L"%ls\\launch.py", root);
    swprintf(config, PATH_CAP, L"%ls\\config.toml", root);
    if (GetFileAttributesW(python) == INVALID_FILE_ATTRIBUTES ||
        GetFileAttributesW(script) == INVALID_FILE_ATTRIBUTES) {
        return fail(L"The application is incomplete. Keep app, runtime and launch.py beside this EXE.", 2, interactive);
    }
    if (argc == 1 && !product && GetFileAttributesW(config) == INVALID_FILE_ATTRIBUTES) {
        return fail(L"Please supply --config followed by your configuration file path, or create config.toml beside this EXE. See README.md. Do not use the example without configuring it.", 2, interactive);
    }
    /* Restrict dependency lookup to the application runtime and system locations. */
    if (!SetDefaultDllDirectories(LOAD_LIBRARY_SEARCH_DEFAULT_DIRS)) {
        return fail(L"Cannot configure DLL search paths.", (int)GetLastError(), interactive);
    }
    HMODULE module = LoadLibraryExW(library, NULL,
        LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR | LOAD_LIBRARY_SEARCH_DEFAULT_DIRS);
    if (!module) {
        return fail(L"Cannot load the bundled runtime. Check runtime files and the Microsoft Visual C++ x64 runtime.", (int)GetLastError(), interactive);
    }
    PythonMain python_main = (PythonMain)GetProcAddress(module, "Py_Main");
    if (!python_main) {
        return fail(L"The bundled Python runtime is incompatible.", 2, interactive);
    }
    wchar_t **arguments = calloc((size_t)argc + 8, sizeof(wchar_t *));
    if (!arguments) return fail(L"Insufficient memory.", 1, interactive);
    int count = 0;
    /* Preserve sys.executable as bundled python.exe for worker/multiprocessing. */
    arguments[count++] = python;
    arguments[count++] = L"-I";
    arguments[count++] = L"-B";
    arguments[count++] = script;
    arguments[count++] = role;
    if (argc == 1 && !product) {
        arguments[count++] = L"--config";
        arguments[count++] = config;
    } else {
        for (int i = 1; i < argc; i++) arguments[count++] = argv[i];
    }
    int result = python_main(count, arguments);
    free(arguments);
    /* Keep the DLL loaded until process exit: extensions may have shutdown hooks. */
    if (result && interactive) {
        MessageBoxW(NULL, L"服务启动或运行失败，请检查控制台中的错误信息和配置。",
            L"iVistek Studio", MB_OK | MB_ICONERROR);
    }
    return result;
}
