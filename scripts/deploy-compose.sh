#!/usr/bin/env bash
# Sourced after the caller constructs its base compose array. No environment is printed.
case "${DEPLOY_MODEL:-external}" in
    external) ;;
    cpu) compose+=(-f compose.model.yaml) ;;
    gpu) compose+=(-f compose.model.yaml -f compose.model-gpu.yaml) ;;
    *) echo 'DEPLOY_MODEL must be external, cpu or gpu.' >&2; exit 2 ;;
esac
