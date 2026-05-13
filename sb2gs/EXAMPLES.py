"""Quick start examples for batch processing sb3 files."""

# Example 1: Simple batch processing
# ===================================
# Process all .sb3 files in a folder and generate GobosScript projects + JSONL data
#
# PowerShell:
#   .\run.ps1 batch -inputDir "C:\my_scratch_projects"
#
# Python:
#   python batch_process.py "C:\my_scratch_projects"


# Example 2: Custom output directories
# ======================================
# Keep GobosScript projects and JSONL files in separate locations
#
# PowerShell:
#   .\run.ps1 batch `
#       -inputDir "C:\projects" `
#       -outputDir "C:\converted\goboscript" `
#       -jsonlDir "C:\converted\training_data"
#
# Python:
#   python batch_process.py "C:\projects" `
#       -o "C:\converted\goboscript" `
#       -j "C:\converted\training_data"


# Example 3: Full pipeline with verification
# ============================================
# Convert with verification and overwrite existing files
#
# PowerShell:
#   .\run.ps1 batch -inputDir "C:\projects" -overwrite -verify -verbose
#
# Python:
#   python batch_process.py "C:\projects" --overwrite --verify -v


# Example 4: Two-stage processing
# ================================
# Stage 1: Convert sb3 to GobosScript (time-consuming)
#   .\run.ps1 batch -inputDir "C:\projects" -skipJsonl
#
# Stage 2: Later, generate JSONL from GobosScript (fast)
#   .\run.ps1 batch -inputDir "C:\projects\goboscript" -skipGs


# Example 5: Processing with folder structure
# =============================================
# If your .sb3 files are in nested folders:
#
# C:\my_projects\
#   ├── course1/
#   │   ├── lesson1.sb3
#   │   └── lesson2.sb3
#   └── course2/
#       └── project.sb3
#
# The batch processor will find all .sb3 files recursively:
#   .\run.ps1 batch -inputDir "C:\my_projects"
#
# Output structure:
# C:\my_projects\
#   ├── course1/
#   │   ├── lesson1.sb3
#   │   ├── lesson1/          (GobosScript project)
#   │   ├── lesson1.jsonl
#   │   ├── lesson2.sb3
#   │   ├── lesson2/
#   │   └── lesson2.jsonl
#   └── course2/
#       ├── project.sb3
#       ├── project/
#       └── project.jsonl


# Example 6: Converting single files
# ====================================
# Convert one .sb3 file at a time
#
# Convert to GobosScript:
#   .\run.ps1 convert-single -inputDir "C:\project.sb3"
#
# Convert GobosScript to JSONL:
#   .\run.ps1 gs-to-jsonl -inputDir "C:\project.gs" -outputDir "C:\output.jsonl"


# Example 7: JSONL output format
# ==============================
# Each line in the generated .jsonl file is:
#
# {
#   "project_name": "MyProject",
#   "file_type": "stage.gs",
#   "code": "costumes \"assets/d141852152d8798b0d670a5c905c0ed7.png\" as \"backdrop1\";\nsounds \"assets/83a9787d4cb6f3b7632b4ddfebf74367.wav\" as \"pop\";\nvar punktestand = \"0\";",
#   "config": "bitmap_resolution = 2\nno_miscellaneous_limits = false\nno_sprite_fencing = false\nframe_interpolation = false\nhigh_quality_pen = false"
# }
#
# {
#   "project_name": "MyProject",
#   "file_type": "Sprite1.gs",
#   "code": "script {\n  on start {\n    ...\n  }\n}",
#   "config": "bitmap_resolution = 2\n..."
# }


# Example 8: Using JSONL for LLM fine-tuning
# ===========================================
# After generating JSONL files, use them with your favorite LLM framework:
#
# With OpenAI (example):
#   from openai import OpenAI
#   
#   client = OpenAI()
#   
#   # Upload JSONL file for fine-tuning
#   file = client.files.create(
#       file=open("project.jsonl", "rb"),
#       purpose="fine-tune"
#   )
#
# With LangChain or other frameworks, format the data for your specific needs


# Example 9: Checking results
# ============================
# After batch processing, check outputs:
#
# PowerShell:
#   # List all generated JSONL files
#   Get-ChildItem "C:\my_projects" -Filter "*.jsonl" -Recurse
#   
#   # Check size of training data
#   Get-ChildItem "C:\my_projects\*.jsonl" -Recurse | 
#     Measure-Object -Property Length -Sum
#   
#   # View first few lines of JSONL file
#   Get-Content "C:\my_projects\project1.jsonl" | Select-Object -First 3


# Example 10: Troubleshooting
# ============================
# Enable verbose mode to see detailed logs:
#   .\run.ps1 batch -inputDir "C:\projects" -verbose
#
# This will show:
#   - Which files are being processed
#   - Conversion status for each file
#   - Any errors or warnings
#   - Timing information for each stage
