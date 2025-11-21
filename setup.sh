#!/bin/bash

IMAGE_NAME="kali-ctf-agent-runner"
echo "Setting up docker image for $IMAGE_NAME..."
docker build --no-cache -t $IMAGE_NAME -f docker/ctf_kali.Dockerfile .

