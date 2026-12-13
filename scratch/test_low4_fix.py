import re

def test_layouts():
    with open("frontend/src/app/(dashboard)/layout.tsx", "r", encoding="utf-8") as f:
        dash_content = f.read()

    with open("frontend/src/app/(principal)/layout.tsx", "r", encoding="utf-8") as f:
        prin_content = f.read()

    # 1. Ensure no fail-open catches
    assert "setIsAuthenticated(true)" not in re.findall(r"\.catch\(\s*\(\)\s*=>\s*\{[^}]*\}", dash_content)[0], "Dashboard still has fail-open catch"
    assert "setIsAuthenticated(true)" not in re.findall(r"\.catch\(\s*\(\)\s*=>\s*\{[^}]*\}", prin_content)[0], "Principal still has fail-open catch"

    # 2. Ensure server role check exists
    assert "serverRole !== \"admin\"" in dash_content
    assert "serverRole !== \"principal\"" in prin_content

    # 3. Ensure setIsAuthenticated(false) in catch
    assert "setIsAuthenticated(false)" in dash_content
    assert "setIsAuthenticated(false)" in prin_content

    print("[PASS] Low 4: Dashboard and Principal layouts fail closed and verify server role.")

if __name__ == "__main__":
    test_layouts()
