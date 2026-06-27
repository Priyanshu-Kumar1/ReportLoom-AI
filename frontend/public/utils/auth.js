const API_ORIGIN = (() => { try { const s = localStorage.getItem('ANALYDOCS_API'); if (window.ANALYDOCS_API || s) return (window.ANALYDOCS_API || s).replace(/\/$/, ''); } catch (e) {} return ['localhost', '127.0.0.1', '[::1]'].includes(location.hostname) ? `${location.protocol}//${location.hostname}:8000` : location.origin; })();
const base_url = API_ORIGIN + '/api/';

async function login() {
    console.log('Login function called');
    const username_input = document.querySelector('.login-username-input')
    const password_input = document.querySelector('.login-password-input')

    const username = username_input.value.trim();
    const password = password_input.value.trim();
    if (!username || !password) {
        alert('Username and password cannot be empty');
        return;
    }

    try {
        const response = await fetch(base_url + 'auth/login/', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json'
            },
            body: JSON.stringify({ username, password }),
            credentials: 'include',
        });

        if (!response.ok) {
            throw new Error('Login failed');
        }

        // straight to the console: no pop-up in the way
        window.location.href = '/console';
    } catch (error) {
        console.error('Login error:', error);
        const box = document.querySelector('.auth-error');
        if (box) { box.textContent = 'Wrong username or password, or the server is not reachable.'; box.hidden = false; }
        else alert('Login failed. Please try again.');
    }
}

async function signup() {
    console.log('Signup function called');
    const username_input = document.querySelector('.signup-username-input');
    const email_input = document.querySelector('.signup-email-input');
    const password_input = document.querySelector('.signup-password-input');

    const username = username_input.value.trim();
    const email = email_input.value.trim();
    const password = password_input.value.trim();
    if (!username || !email || !password) {
        alert('Username, email, and password cannot be empty');
        return;
    }

    try {
        const response = await fetch(base_url + 'auth/register/', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json'
            },
            body: JSON.stringify({ username, email, password }),
            credentials: 'include',
        });

        if (!response.ok) {
            throw new Error('Signup failed');
        }

        const data = await response.json();
        alert(`Signup successful! Welcome ${data.username || username}`);
    } catch (error) {
        console.error('Signup error:', error);
        alert('Signup failed. Please try again.');
    }
}

// Attach functions to window object so they can be accessed globally
window.login = login;
window.signup = signup;

window.refreshToken = async () => {
    try {
        const response = await fetch(base_url + 'auth/refresh/', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json'
            },
            credentials: 'include',
        });

        if (!response.ok) {
            throw new Error('Token refresh failed');
        }

        const data = await response.json();
        alert('Token refreshed successfully');
        return data;
    } catch (error) {
        console.error('Token refresh error:', error);
        alert('Failed to refresh token. Please log in again.');
    }
}