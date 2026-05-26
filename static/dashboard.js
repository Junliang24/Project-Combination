document.addEventListener("DOMContentLoaded", function () {

    // 🔥 REOPEN MODAL AFTER REFRESH
    const modalState = localStorage.getItem("openModal");

    if (modalState === "add") {
        const modal = document.getElementById("addModal");
        if (modal) modal.style.display = "flex";
        localStorage.removeItem("openModal");
    }

    if (modalState === "edit") {
        const modal = document.getElementById("editModal");
        if (modal) modal.style.display = "flex";
        localStorage.removeItem("openModal");
    }
    const addModal = document.getElementById("addModal");
    const openAddModalBtn = document.getElementById("openAddModalBtn");
    const closeAddModalBtn = document.getElementById("closeAddModalBtn");

    const addNameInput = document.getElementById("add_name");
    const addCategoryInput = document.getElementById("add_category");
    const addExpiryInput = document.getElementById("add_expiry");

    const isAdmin = document.body.dataset.role === "admin";

    // ========================
    // ADD MODAL
    // ========================
    function openAddModal() {
        if (addNameInput) addNameInput.value = "";
        if (addCategoryInput) addCategoryInput.value = "";
        if (addExpiryInput) addExpiryInput.value = "";

        // 🔥 CLEAR FILE INPUT
        const input = document.getElementById("addFileInput");
        const preview = document.getElementById("addFilePreview");

        if (input) {
            input.value = "";
            input._files = [];
        }

        if (preview) {
            preview.innerHTML = "";
        }

        if (addModal) addModal.style.display = "flex";
    }

    

    function closeAddModal() {
        if (addModal) addModal.style.display = "none";
    }

    if (openAddModalBtn) {
        openAddModalBtn.addEventListener("click", openAddModal);
    }

    if (closeAddModalBtn) {
        closeAddModalBtn.addEventListener("click", closeAddModal);
    }

    // ========================
    // EDIT MODAL
    // ========================
    let editModal = null;
    let closeEditModalBtn = null;
    let editForm = null;
    let editNameInput = null;
    let editCategoryInput = null;
    let editExpiryInput = null;

    function openEditModal(itemId, itemName, category, expiryDate, reminder) {

        if (editNameInput) editNameInput.value = itemName;
        if (editCategoryInput) editCategoryInput.value = category;
        if (editExpiryInput) editExpiryInput.value = expiryDate;
        if (editForm) editForm.action = "/edit_item/" + itemId;
        if (editModal) editModal.style.display = "flex";
    }

    editModal = document.getElementById("editModal");
    closeEditModalBtn = document.getElementById("closeEditModalBtn");
    editForm = document.getElementById("editForm");

    editNameInput = document.getElementById("edit_name");
    editCategoryInput = document.getElementById("edit_category");
    editExpiryInput = document.getElementById("edit_expiry");

   window.initializeEditButtons = function () {

        const editButtons = document.querySelectorAll(".edit-btn");

        // 🔥 CLEAR FILE INPUT
        const editInput = document.getElementById("editFileInput");
        const editPreview = document.getElementById("editFilePreview");

        if (editInput) {
            editInput.value = "";
            editInput._files = [];
        }

        if (editPreview) {
            editPreview.innerHTML = "";
        }

        editButtons.forEach(function (button) {

            button.addEventListener("click", function () {

                // 🔥 CLEAR FILE INPUT (THIS IS THE FIX)
                const editInput = document.getElementById("editFileInput");
                const editPreview = document.getElementById("editFilePreview");

                if (editInput) {
                    editInput.value = "";
                    editInput._files = [];
                }

                if (editPreview) {
                    editPreview.innerHTML = "";
                }

                // ========================
                // YOUR EXISTING CODE
                // ========================
                const itemId = this.dataset.id;
                const itemName = this.dataset.name;
                const category = this.dataset.category;
                const expiryDate = this.dataset.expiry;
                const remarks = this.dataset.remarks;

                document.getElementById("editForm").action =
                    `/edit_item/${itemId}`;

                document.getElementById("edit_name").value =
                    itemName;

                document.getElementById("edit_expiry").value =
                    expiryDate;

                document.getElementById("edit_remarks").value =
                    remarks;

                const editSelect =
                    document.getElementById("edit_category");

                if (![...editSelect.options].some(o => o.value === category)) {

                    const option = new Option(category, category);

                    editSelect.appendChild(option);

                }

                editSelect.value = category;

                document.getElementById("editModal")
                    .style.display = "flex";

            });

        });

    }

    function closeEditModal() {
        if (editModal) editModal.style.display = "none";
    }

    if (closeEditModalBtn) {
        closeEditModalBtn.addEventListener("click", closeEditModal);
    }

    // ========================
    // CLOSE MODALS
    // ========================
    window.addEventListener("click", function (event) {
        if (event.target === addModal) closeAddModal();
        if (event.target === editModal) closeEditModal();
    });

    document.addEventListener("keydown", function (event) {
        if (event.key === "Escape") {
            closeAddModal();
            closeEditModal();
        }
    });

    // ========================
    // FILTER + SEARCH
    // ========================
    const searchInput = document.getElementById("searchInput");
    const categoryFilter = document.getElementById("categoryFilter");
    const expiryFilter = document.getElementById("expiryFilter");
    const rows = document.querySelectorAll(".item-row");

    function filterTable() {
        const searchValue = searchInput.value.toLowerCase();
        const categoryValue = categoryFilter.value.toLowerCase();
        const expiryValue = expiryFilter.value;

        rows.forEach(row => {
            const name = row.dataset.name;
            const category = row.dataset.category;

            const matchSearch = name.includes(searchValue);
            const matchCategory = !categoryValue || category === categoryValue;

            let matchExpiry = true;
            if (expiryValue) {
                const expiryText = row.children[2].innerText.trim();
                const expiryDate = new Date(expiryText + "T00:00:00");
                if (!isNaN(expiryDate)) {
                    const today = new Date();
                    const diffTime = expiryDate - today;
                    const diffDays = Math.floor(diffTime / (1000 * 60 * 60 * 24));

                    if (expiryValue === "expired") {
                        matchExpiry = diffDays < 0;
                    } else if (expiryValue === "expiring-3m") {
                        matchExpiry = diffDays >= 0 && diffDays <= 90;
                    } else if (expiryValue === "expiring-6m") {
                        matchExpiry = diffDays > 90 && diffDays <= 180;
                    }
                } else {
                    matchExpiry = false;
                }
            }

            row.style.display = (matchSearch && matchCategory && matchExpiry) ? "" : "none";
        });
    }

    if (searchInput) searchInput.addEventListener("input", filterTable);
    if (categoryFilter) categoryFilter.addEventListener("change", filterTable);
    if (expiryFilter) expiryFilter.addEventListener("change", filterTable);

    // ========================
    // EXPIRY HIGHLIGHT
    // ========================
    function highlightExpiry() {
        const today = new Date();

        rows.forEach(row => {
            const expiryText = row.children[2].innerText.trim();
            const expiryDate = new Date(expiryText + "T00:00:00");

            if (isNaN(expiryDate)) return;

            const diffTime = expiryDate - today;
            const diffDays = Math.floor(diffTime / (1000 * 60 * 60 * 24));

            row.classList.remove("expiry-3m", "expiry-6m");

            if (diffDays <= 90) {
                row.classList.add("expiry-3m");
            } else if (diffDays <= 180) {
                row.classList.add("expiry-6m");
            }
        });
    }

    highlightExpiry();

    initializeEditButtons();

    // ========================
    // 🔥 CATEGORY ADD / DELETE (NEW)
    // ========================
    window.addCategory = function () {
        const name = document.getElementById("newCategoryInput").value;

        if (!name) {
            alert("Enter category name");
            return;
        }

        fetch("/add_category", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ category: name })
        })
        .then(res => {
            if (res.ok) {

                location.reload();   // 🔥 REFRESH

            } else {
                alert("Category exists or error");
            }
        });
    };

    window.deleteCategory = function () {
        const select = document.getElementById("manageCategorySelect");
        const selected = select.value.trim();

        if (!selected) {
            alert("Select a category first");
            return;
        }

        if (!confirm("Delete this category?")) return;

        const formData = new FormData();
        formData.append("category", selected);

        fetch("/delete_category", {
            method: "POST",
            body: formData
        })
        .then(res => {
            if (res.ok) {

                location.reload();
            } else {
                alert("Cannot delete category because it is still used by items.");
            }
        });
    };

    function setupDropZone(zoneId, inputId, previewId) {
    const zone = document.getElementById(zoneId);
    const input = document.getElementById(inputId);
    const preview = document.getElementById(previewId);

    if (!zone || !input) return;

    zone.addEventListener("click", () => input.click());

    zone.addEventListener("dragover", (e) => {
        e.preventDefault();
        zone.classList.add("dragover");
    });

    zone.addEventListener("dragleave", () => {
        zone.classList.remove("dragover");
    });

    zone.addEventListener("drop", (e) => {
        e.preventDefault();
        zone.classList.remove("dragover");

       const newFiles = e.dataTransfer.files;

        // 🔥 MERGE EXISTING + NEW FILES
        const existingFiles = input.files;
        const dataTransfer = new DataTransfer();

        // add existing files
        for (let file of existingFiles) {
            dataTransfer.items.add(file);
        }

        // add new files
        for (let file of newFiles) {
            dataTransfer.items.add(file);
        }

        // validate combined
        if (!validateFiles(dataTransfer.files)) return;

        // set merged files
        input.files = dataTransfer.files;

        showPreview(input.files, preview);
            });

    input.addEventListener("change", () => {

        const newFiles = input.files;
        const existingFiles = input._files || [];
        const dataTransfer = new DataTransfer();

        // keep old files
        for (let file of existingFiles) {
            dataTransfer.items.add(file);
        }

        // add new files
        for (let file of newFiles) {
            dataTransfer.items.add(file);
        }

        if (!validateFiles(dataTransfer.files)) {
            input.value = "";
            return;
        }

        input.files = dataTransfer.files;
        input._files = dataTransfer.files;  // 🔥 store manually

        showPreview(input.files, preview);
    });
}

    function showPreview(files, preview) {
        if (!preview) return;

        preview.innerHTML = "";

        Array.from(files).forEach(file => {
            preview.innerHTML += `<div>${file.name}</div>`;
        });
    }

    const MAX_FILES = 5;
    const ALLOWED_TYPES = [
        "image/jpeg",
        "image/png",
        "application/pdf",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    ];

    function validateFiles(files) {
        if (files.length > MAX_FILES) {
            alert("Maximum 5 files allowed.");
            return false;
        }

        for (let file of files) {
            if (!ALLOWED_TYPES.includes(file.type)) {
                alert(`File "${file.name}" is not allowed.`);
                return false;
            }
        }

        return true;
    }

    // 🔥 INIT BOTH
    setupDropZone("addDropZone", "addFileInput", "addFilePreview");
    setupDropZone("editDropZone", "editFileInput", "editFilePreview");

        
    });

// 🔥 MAKE FUNCTIONS GLOBAL (FIX)
function openFileModal(files) {
    let html = "";

    files.forEach(f => {
        html += `
            <div style="display:flex; justify-content:space-between; margin-bottom:8px;">
                
                <a href="/static/uploads/${f.filename}" target="_blank">
                    ${f.filename}
                </a>

                <form method="POST" action="/delete_file/${f.id}">
                    <button class="delete-btn">Delete</button>
                </form>

            </div>
        `;
    });

    document.getElementById("fileList").innerHTML = html;
    document.getElementById("fileModal").style.display = "flex";
}

function closeFileModal() {
    document.getElementById("fileModal").style.display = "none";
}

function openFileModalFromBtn(btn) {
    const files = JSON.parse(btn.dataset.files);
    openFileModal(files);
}

function toggleCategoryBox() {
    const box = document.getElementById("categoryBox");

    if (box.style.display === "none" || box.style.display === "") {
        box.style.display = "block";

        // 🔥 SAVE STATE
        localStorage.setItem("categoryOpen", "true");

    } else {
        box.style.display = "none";

        // 🔥 SAVE STATE
        localStorage.setItem("categoryOpen", "false");
    }
}

// 🔥 KEEP CATEGORY BOX OPEN AFTER REFRESH
document.addEventListener("DOMContentLoaded", function () {
    const box = document.getElementById("categoryBox");

    if (localStorage.getItem("categoryOpen") === "true") {
        box.style.display = "block";
    }
});

function toggleReminderInputs() {
    const option = document.getElementById("reminder_option").value;
    const section = document.getElementById("customReminderSection");

    if (option === "custom") {
        section.style.display = "block";
    } else {
        section.style.display = "none";
    }
}