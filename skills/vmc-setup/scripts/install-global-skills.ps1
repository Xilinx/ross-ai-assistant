# Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
# SPDX-License-Identifier: MIT
# PowerShell 7+ is required: under Windows PowerShell 5.1, removing a directory
# symlink can delete the contents of the link's target instead of just the link.
#Requires -Version 7.0

param(
    [string]$ToolkitRoot
)

$ErrorActionPreference = 'Stop'

function Find-ToolkitRoot {
    param([string]$Start)
    $dir = (Resolve-Path -LiteralPath $Start).Path
    while ($dir) {
        $marker = Join-Path $dir 'skills\vmc-setup\SKILL.md'
        if (Test-Path -LiteralPath $marker -PathType Leaf) {
            return $dir
        }
        $parent = Split-Path -Parent $dir
        if ($parent -eq $dir) { break }
        $dir = $parent
    }
    throw "Could not find a repo root containing skills\vmc-setup\SKILL.md above $Start"
}

if (-not $ToolkitRoot) {
    $ToolkitRoot = Find-ToolkitRoot -Start $PSScriptRoot
}

if (-not (Test-Path -LiteralPath $ToolkitRoot -PathType Container)) {
    throw "Toolkit root does not exist: $ToolkitRoot"
}

$skillsSrc = Join-Path $ToolkitRoot 'skills'
if (-not (Test-Path -LiteralPath $skillsSrc -PathType Container)) {
    throw "Missing skills directory: $skillsSrc"
}

$skillDirs = @(
    Get-ChildItem -LiteralPath $skillsSrc -Directory -Filter 'vmc-*' |
        Sort-Object Name
)

if ($skillDirs.Count -eq 0) {
    throw "Found no skills\vmc-* directories under $ToolkitRoot"
}

foreach ($skillDir in $skillDirs) {
    $skillMd = Join-Path $skillDir.FullName 'SKILL.md'
    if (-not (Test-Path -LiteralPath $skillMd -PathType Leaf)) {
        throw "Missing SKILL.md in $($skillDir.FullName)"
    }
}

$skillsRoot = Join-Path $env:USERPROFILE '.agents\skills'
try {
    New-Item -ItemType Directory -Path $skillsRoot -Force | Out-Null
} catch {
    $skillsRoot = Join-Path $env:USERPROFILE '.copilot\skills'
    New-Item -ItemType Directory -Path $skillsRoot -Force | Out-Null
}

function Link-Skill {
    param([string]$SourceDir)
    $linkName = Split-Path $SourceDir -Leaf
    $linkPath = Join-Path $skillsRoot $linkName

    $existing = Get-Item -LiteralPath $linkPath -Force -ErrorAction SilentlyContinue
    if ($null -ne $existing) {
        if (-not $existing.LinkType) {
            throw "$linkPath already exists and is not a symlink. Move or delete it yourself, then re-run."
        }
        Remove-Item -LiteralPath $linkPath -Force
    }

    New-Item -ItemType SymbolicLink -Path $linkPath -Target $SourceDir | Out-Null
    Write-Host "Linked $linkPath -> $SourceDir"
}

foreach ($skillDir in $skillDirs) {
    Link-Skill -SourceDir $skillDir.FullName
}

Write-Host ""
Write-Host "Linked $($skillDirs.Count) skills into $skillsRoot"
