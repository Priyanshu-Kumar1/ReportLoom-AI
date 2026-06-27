const API_ORIGIN = (() => { try { const s = localStorage.getItem('ANALYDOCS_API'); if (window.ANALYDOCS_API || s) return (window.ANALYDOCS_API || s).replace(/\/$/, ''); } catch (e) {} return ['localhost', '127.0.0.1', '[::1]'].includes(location.hostname) ? `${location.protocol}//${location.hostname}:8000` : location.origin; })();
window.createProject = async (formData) => { // Now accepts FormData
    try {
        const response = await fetch(API_ORIGIN + '/api/projectmanager/create/', {
            method: 'POST',
            body: formData, // Send the FormData object directly
            credentials: 'include', // Important for cookies
            // DO NOT set 'Content-Type' header here.
            // The browser will set it correctly to multipart/form-data automatically.
        });

        if (!response.ok) {
            const errorData = await response.json();
            throw new Error(errorData.detail || 'Failed to create project');
        }

        return await response.json();
    } catch (error) {
        if (error.message.includes('expired token')) {
            window.refreshToken();
        }
        alert(`Error creating project: ${error.message}`);
        throw error;
    }
};

window.getProjects = async () => {
    try {
        const response = await fetch(API_ORIGIN + '/api/projectmanager/list/', {
            method: 'GET',
            credentials: 'include', // Important for cookies
        });

        if (!response.ok) {
            const errorData = await response.json();
            throw new Error(errorData.detail || 'Failed to fetch projects');
        }

        return await response.json();

    } catch (error) {
        alert(`Error fetching projects: ${error.message}`);
        throw error;
    }

}

window.handleProjectClick = async (projectId) => {
    try {
        const response = await fetch(`${API_ORIGIN}/api/projectmanager/select?project_id=${projectId}`, {
            method: 'GET',
            credentials: 'include', // Important for cookies
        });
        if (!response.ok) {
            const errorData = await response.json();
            throw new Error(errorData.detail || 'Failed to select project');
        }
        const data = await response.json();
        // Redirecting to the project page
        window.location.href = `/editor?project_id=${projectId}`;

        return data;
        
    } catch (error) {
        alert(`Error selecting project: ${error.message}`);
        throw error;
    }
};
