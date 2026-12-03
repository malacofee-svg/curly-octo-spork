/* Lanceur Windows de Clio5 Codeur : demarre le Python embarque (runtime\pythonw.exe)
   sur app\demarrer.py, sans fenetre console, sans installation de Python. */
#include <windows.h>
#include <wchar.h>

int WINAPI wWinMain(HINSTANCE h, HINSTANCE p, PWSTR args, int show) {
    wchar_t dir[MAX_PATH], py[MAX_PATH], app[MAX_PATH], cmd[3 * MAX_PATH];
    GetModuleFileNameW(NULL, dir, MAX_PATH);
    wchar_t *s = wcsrchr(dir, L'\\');
    if (s) *s = 0;
    swprintf(py, MAX_PATH, L"%ls\\runtime\\pythonw.exe", dir);
    swprintf(app, MAX_PATH, L"%ls\\app", dir);
    swprintf(cmd, 3 * MAX_PATH, L"\"%ls\" -E -s \"%ls\\demarrer.py\"", py, app);
    if (GetFileAttributesW(py) == INVALID_FILE_ATTRIBUTES) {
        MessageBoxW(NULL, L"Dossier 'runtime' introuvable.\nDezippe TOUT le dossier Clio5-Codeur-Windows "
                    L"(pas seulement le .exe) puis relance.", L"Clio5 Codeur", MB_ICONERROR);
        return 1;
    }
    STARTUPINFOW si = { sizeof(si) };
    PROCESS_INFORMATION pi;
    if (!CreateProcessW(py, cmd, NULL, NULL, FALSE, 0, NULL, app, &si, &pi)) {
        MessageBoxW(NULL, L"Impossible de demarrer Python (runtime\\pythonw.exe).", L"Clio5 Codeur", MB_ICONERROR);
        return 1;
    }
    CloseHandle(pi.hThread);
    CloseHandle(pi.hProcess);
    return 0;
}
