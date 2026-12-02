#!/bin/bash
#SBATCH -A class_cse57382398fall2026
#SBATCH -p gpu
#SBATCH --gres=gpu:a100:1
#SBATCH -c 4
#SBATCH --mem=32G
#SBATCH -t 02:00:00
#SBATCH -o text2sql_eval_%j.out
#SBATCH -e text2sql_eval_%j.err

module load mamba cuda-12.1.1-gcc-12.1.0

# Call the environment's Python binary directly
/home/obomotow/.conda/envs/text2sql/bin/python eval_spider.py
