param(
    [Parameter(Mandatory = $true, Position = 0)]
    [string]$Version,

    [string]$Message = ""
)

$ErrorActionPreference = "Stop"
$Version = $Version.Trim().TrimStart("v", "V")
if ($Version -notmatch '^\d+\.\d+\.\d+$') {
    throw "Version must look like 1.2.3 (got '$Version')."
}

$tag = "v$Version"
$status = git status --porcelain
if ($status) {
    throw "Commit or stash the working tree before releasing."
}

if ((git tag --list $tag)) {
    throw "Tag $tag already exists."
}

if (-not $Message) {
    $Message = "RoyalRips $tag"
}

git tag -a $tag -m $Message
git push origin $tag
Write-Host "Pushed $tag. The Publish workflow builds the image and creates the GitHub release."
