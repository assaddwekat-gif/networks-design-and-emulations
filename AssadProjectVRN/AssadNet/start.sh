#!/bin/bash
set -e
cd "$(dirname "$0")"

# ASSADNET — Terminal Identity
# Designed & Developed by Assad

CYAN='\033[1;38;2;85;223;237m'
TEAL='\033[1;38;2;8;145;178m'
GREEN='\033[1;38;2;73;226;170m'
WHITE='\033[1;38;2;234;243;250m'
GRAY='\033[38;2;100;116;139m'
BLUE='\033[38;2;38;57;76m'
RED='\033[1;31m'
RESET='\033[0m'

clear

echo ""
echo -e "${BLUE}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${RESET}"
echo -e "${GRAY}           N E T W O R K   O P E R A T I O N S${RESET}"
echo ""
echo -e "${CYAN}     █████╗ ███████╗███████╗ █████╗ ██████╗ "
echo -e "${CYAN}    ██╔══██╗██╔════╝██╔════╝██╔══██╗██╔══██╗"
echo -e "${CYAN}    ███████║███████╗███████╗███████║██║  ██║"
echo -e "${TEAL}    ██╔══██║╚════██║╚════██║██╔══██║██║  ██║"
echo -e "${TEAL}    ██║  ██║███████║███████║██║  ██║██████╔╝"
echo -e "${TEAL}    ╚═╝  ╚═╝╚══════╝╚══════╝╚═╝  ╚═╝╚═════╝ ${RESET}"
echo ""
echo -e "${GREEN}    ━━━━━━━━━━━━━━━  N E T  ━━━━━━━━━━━━━━━${RESET}"
echo ""
echo -e "${WHITE}          N E T W O R K   I N T E L L I G E N C E${RESET}"
echo -e "${GRAY}                      C E N T E R${RESET}"
echo ""
echo -e "${BLUE}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${RESET}"
echo -e "${GRAY}    ENGINEERED BY   ${CYAN}ASSAD${RESET}"
echo -e "${GRAY}    PROJECT         ${WHITE}NETWORK DESIGN${RESET}"
echo -e "${GRAY}    ARCHITECTURE    ${WHITE}MULTI-ISP RESILIENCE${RESET}"
echo -e "${GRAY}    ENVIRONMENT     ${WHITE}CONTAINERLAB / DOCKER${RESET}"
echo -e "${GRAY}    COPYRIGHT       ${WHITE}2026${RESET}"
echo -e "${BLUE}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${RESET}"

echo ""
echo -e "${CYAN}    SYSTEM DIAGNOSTICS${RESET}"
echo ""

check() {
    local label="$1"
    shift

    printf "    %-30s" "$label"

    if "$@" >/dev/null 2>&1; then
        echo -e "${GREEN}[ READY ]${RESET}"
    else
        echo -e "${RED}[ ERROR ]${RESET}"
        return 1
    fi

    sleep 0.25
}

check "Python Environment" test -x .venv/bin/python
check "Docker Engine" docker info
check "Containerlab Engine" command -v containerlab
check "Dashboard Application" test -s dashboard/assadnet_dashboard_hybrid.py
check "Flask Framework" .venv/bin/python -c "import flask"

echo ""
echo -e "${CYAN}    INITIALIZING ASSADNET${RESET}"
echo ""

for ((i=0; i<=30; i++)); do
    percent=$((i * 100 / 30))

    printf "\r    ${BLUE}[${RESET}${CYAN}"

    for ((j=0; j<i; j++)); do
        printf "█"
    done

    printf "${GRAY}"

    for ((j=i; j<30; j++)); do
        printf "░"
    done

    printf "${BLUE}]${RESET} ${GREEN}%3d%%${RESET}" "$percent"

    sleep 0.04
done

echo ""
echo ""
echo -e "${BLUE}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${RESET}"
echo -e "${GREEN}    ● PRE-FLIGHT CHECKS COMPLETE${RESET}"
echo ""
echo -e "${GRAY}    ACCESS URL    ${CYAN}http://localhost:8080${RESET}"
echo -e "${GRAY}    CONNECTION    ${WHITE}SECURE SSH TUNNEL${RESET}"
echo -e "${GRAY}    AUTHOR        ${CYAN}ASSAD${RESET}"
echo ""
echo -e "${BLUE}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${RESET}"
echo -e "${GRAY}    Starting AssadNet Intelligence Center...${RESET}"
echo ""

exec .venv/bin/python dashboard/assadnet_dashboard_hybrid.py
